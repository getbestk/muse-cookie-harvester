from __future__ import annotations

import asyncio
import hashlib
import html
import json
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, quote, unquote, urlsplit

import httpx

SUBJECT_RE = re.compile(r'<div[^>]*class="mail-subject"[^>]*>(.*?)</div>', re.S | re.I)
SENDER_RE = re.compile(r'<div[^>]*class="sender-address"[^>]*>(.*?)</div>', re.S | re.I)
TIME_RE = re.compile(
    r'<span[^>]*class="meta-label"[^>]*>\s*(?:时间|Time)[:：]?\s*</span>\s*<span[^>]*class="meta-value"[^>]*>(.*?)</span>',
    re.S | re.I,
)
MAIL_BODY_START_RE = re.compile(r'<div[^>]*class="mail-content"[^>]*>', re.S | re.I)

API_BASE_RE = re.compile(r"""(?:const|let|var)\s+API_BASE\s*=\s*["']([^"']*)["']""")
SPA_PATH_TOKEN_RE = re.compile(r"^/(?:a|api/v1/code)/(.+)$", re.I)
CODE_VALUE_RE = re.compile(r"^\d{6,8}$")
EMAIL_IN_STR_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

# High-precision patterns for Meta / Muse login verification codes (6-8 digits)
CODE_PATTERNS = (
    re.compile(
        r"(?:use\s+code|login\s+code|verification\s+code|security\s+code|confirm(?:ation)?\s+code|recovery\s+code|验证码)[^\d]{0,20}(\d{6,8})\b",
        re.I,
    ),
    re.compile(
        r"\b(\d{6,8})\s+(?:to\s+log\s+in|is\s+your\s+(?:meta|muse|login|verification)\s+code)",
        re.I,
    ),
    re.compile(r"(?:code|代码)\s*[:：]?\s*(\d{6,8})\b", re.I),
)

SUSPENDED_HINTS = (
    "action needed on your meta account",
    "you have 30 days to take action",
    "your meta account has been suspended",
    "account has been disabled",
    "appeal this decision",
    "suspended your account",
)


@dataclass
class MailSnapshot:
    subject: str = ""
    sender: str = ""
    timestamp: str = ""
    body_text: str = ""
    code: str | None = None
    fingerprint: str = ""
    is_suspended_notice: bool = False
    is_empty: bool = False
    is_invalid_mailbox: bool = False
    invalid_reason: str = ""


def _strip_html(raw: str) -> str:
    cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def extract_code_from_text(subject: str, body_text: str) -> str | None:
    for text in (subject, body_text):
        if not text:
            continue
        for pat in CODE_PATTERNS:
            m = pat.search(text)
            if m:
                return m.group(1)
    # Fallback: standalone 6-8 digit code in subject
    m = re.search(r"\b(\d{6,8})\b", subject or "")
    if m:
        return m.group(1)
    return None


def resolve_spa_code_endpoint(mail_url: str, html_body: str) -> str | None:
    """Detect SPA mailbox viewer HTML referencing `/api/v1/code/` and return its JSON API URL."""
    if not html_body or "/api/v1/code/" not in html_body:
        return None

    parts = urlsplit(mail_url)
    if not parts.scheme or not parts.netloc:
        return None

    qs = parse_qs(parts.query)
    token = ""
    for key in ("id", "token", "u", "email"):
        vals = qs.get(key)
        if vals and vals[0].strip():
            token = vals[0].strip()
            break

    if not token:
        m = SPA_PATH_TOKEN_RE.match(parts.path or "")
        if m and not m.group(1).lower().endswith(".html"):
            token = unquote(m.group(1)).strip()

    if not token and parts.fragment:
        token = unquote(parts.fragment).strip()

    if not token:
        return None

    api_base = ""
    base_m = API_BASE_RE.search(html_body)
    if base_m:
        api_base = base_m.group(1).strip().rstrip("/")

    if api_base.startswith(("http://", "https://")):
        origin = api_base
    else:
        origin = f"{parts.scheme}://{parts.netloc}{api_base}"

    return f"{origin}/api/v1/code/{quote(token, safe='')}?format=json"


def resolve_tempmail_plus_target(mail_url: str) -> tuple[str, str, str] | None:
    """Detect `tempmail.plus` mailbox URLs and return `(origin, email, epin)`.

    Supports URLs like:
    - `https://tempmail.plus/en/?user@merepost.com`
    - `https://tempmail.plus/zh/?email=user@mailto.plus&epin=1234`
    - `https://tempmail.plus/en/#!user@rover.info`
    - `https://tempmail.plus/api/mails?email=user@fexpost.com&epin=`
    """
    parts = urlsplit(mail_url)
    host = (parts.hostname or "").lower()
    if host != "tempmail.plus" and not host.endswith(".tempmail.plus"):
        return None
    if not parts.scheme or not parts.netloc:
        return None

    qs = parse_qs(parts.query, keep_blank_values=True)
    epin = (qs.get("epin") or [""])[0].strip()

    email = ""
    for key in ("email", "e", "account", "addr"):
        vals = qs.get(key)
        if vals and EMAIL_IN_STR_RE.fullmatch(vals[0].strip()):
            email = vals[0].strip()
            break

    if not email and parts.query:
        # Handle bare query syntax: `https://tempmail.plus/en/?user@merepost.com`
        m = EMAIL_IN_STR_RE.search(unquote(parts.query))
        if m:
            email = m.group(0)

    if not email and parts.fragment:
        m = EMAIL_IN_STR_RE.search(unquote(parts.fragment))
        if m:
            email = m.group(0)

    if not email:
        return None

    origin = f"{parts.scheme}://{parts.netloc}"
    return origin, email, epin


def parse_mail_response(content_type: str, body: str) -> MailSnapshot:
    """Parse XMmail HTML, SPA JSON, tempmail.plus JSON, or generic JSON/plain-text mail API response."""
    if not body or not body.strip():
        return MailSnapshot(is_empty=True, fingerprint="empty")

    ct = (content_type or "").lower()
    if "application/json" in ct or body.lstrip().startswith("{"):
        try:
            data = json.loads(body)
            if isinstance(data, dict):
                # Support common JSON mail API shapes (including `{status_code: 0, data: {...}}` and tempmail.plus `mail_list`)
                msg: dict = data
                for list_key in ("mail_list", "messages", "mails", "data", "items"):
                    if list_key in data:
                        val = data.get(list_key)
                        if isinstance(val, list):
                            if not val:
                                return MailSnapshot(is_empty=True, fingerprint="empty")
                            if isinstance(val[0], dict):
                                msg = val[0]
                                break
                        elif isinstance(val, dict):
                            msg = val
                            break

                api_status = str(msg.get("status") or "").strip().lower()
                if api_status == "invalid":
                    reason_code = str(msg.get("reason") or "").strip()
                    reason_msg = str(msg.get("message") or "").strip()
                    if reason_code == "mailbox_alias_deleted":
                        detail = reason_msg or "该邮箱子别名已被停收新邮件 (mailbox_alias_deleted)"
                    else:
                        detail = reason_msg or reason_code or "接码链接不可用"
                    return MailSnapshot(
                        is_empty=True,
                        is_invalid_mailbox=True,
                        invalid_reason=detail,
                        fingerprint=f"invalid:{reason_code or detail[:40]}",
                    )

                if api_status in ("waiting", "pending", "empty", "error"):
                    return MailSnapshot(
                        is_empty=True,
                        fingerprint=f"status:{api_status}",
                    )

                subject = str(msg.get("subject") or msg.get("title") or "")
                sender = str(msg.get("from") or msg.get("from_mail") or msg.get("sender") or "")
                mail_id = str(msg.get("mail_id") or msg.get("id") or "")
                ts = str(
                    msg.get("sent_at")
                    or msg.get("received_at")
                    or msg.get("date")
                    or msg.get("time")
                    or msg.get("timestamp")
                    or msg.get("created_at")
                    or ""
                )
                raw_content = str(
                    msg.get("text") or msg.get("body") or msg.get("html") or msg.get("content") or ""
                )
                body_text = _strip_html(raw_content) if "<" in raw_content else raw_content.strip()
                raw_code = str(msg.get("code") or "").strip()
                code = raw_code if CODE_VALUE_RE.fullmatch(raw_code) else extract_code_from_text(subject, body_text)
                fp = hashlib.sha256(f"{mail_id}|{ts}|{subject}|{code}|{body_text[:200]}".encode()).hexdigest()[:16]
                combined = f"{subject} {body_text}".lower()
                return MailSnapshot(
                    subject=subject,
                    sender=sender,
                    timestamp=ts,
                    body_text=body_text[:2000],
                    code=code,
                    fingerprint=fp,
                    is_suspended_notice=any(h in combined for h in SUSPENDED_HINTS),
                    is_empty=not (subject or body_text or code),
                )
        except Exception:
            pass

    # XMmail HTML parsing
    sub_m = SUBJECT_RE.search(body)
    snd_m = SENDER_RE.search(body)
    time_m = TIME_RE.search(body)

    subject = _strip_html(sub_m.group(1)) if sub_m else ""
    sender = _strip_html(snd_m.group(1)) if snd_m else ""
    timestamp = _strip_html(time_m.group(1)) if time_m else ""

    body_chunk = body
    start_m = MAIL_BODY_START_RE.search(body)
    if start_m:
        body_chunk = body[start_m.end():]
    body_text = _strip_html(body_chunk)

    is_empty = not subject and (
        "暂无邮件" in body_text or "no mail" in body_text.lower() or "empty" in body_text.lower()
    )
    code = extract_code_from_text(subject, body_text)
    fp = hashlib.sha256(f"{timestamp}|{subject}|{code}|{body_text[:240]}".encode()).hexdigest()[:16]
    combined = f"{subject} {body_text}".lower()
    is_suspended = any(h in combined for h in SUSPENDED_HINTS)

    return MailSnapshot(
        subject=subject,
        sender=sender,
        timestamp=timestamp,
        body_text=body_text[:2000],
        code=code,
        fingerprint=fp,
        is_suspended_notice=is_suspended,
        is_empty=is_empty,
    )


class MailClient:
    """Async HTTP client for fetching & polling verification codes from mail URLs."""

    def __init__(self, timeout_sec: float = 15.0) -> None:
        self.timeout_sec = timeout_sec
        self._resolved_endpoints: dict[str, str] = {}
        self._tempmail_detail_cache: dict[tuple[str, str], MailSnapshot] = {}

    async def _fetch_tempmail_plus(self, client: httpx.AsyncClient, origin: str, email: str, epin: str) -> MailSnapshot:
        q_email = quote(email, safe="")
        q_epin = quote(epin, safe="")
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "application/json",
            "Referer": f"{origin}/en/",
        }
        list_url = f"{origin}/api/mails?email={q_email}&limit=10&epin={q_epin}"
        resp = await client.get(list_url, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        mail_list = data.get("mail_list") if isinstance(data, dict) else None
        if not isinstance(mail_list, list) or not mail_list:
            return MailSnapshot(is_empty=True, fingerprint="empty")

        latest = mail_list[0]
        mail_id = str(latest.get("mail_id") or data.get("first_id") or "").strip()
        cache_key = (email.lower(), mail_id)
        if mail_id and cache_key in self._tempmail_detail_cache:
            return self._tempmail_detail_cache[cache_key]

        list_snap = parse_mail_response("application/json", resp.text)
        # Fetch full message detail for the latest mail_id so body-only codes and suspension notices are captured
        if mail_id:
            try:
                det_url = f"{origin}/api/mails/{quote(mail_id, safe='')}?email={q_email}&epin={q_epin}"
                det_resp = await client.get(det_url, headers=headers)
                if det_resp.status_code == 200:
                    det_data = det_resp.json()
                    if isinstance(det_data, dict):
                        if "mail_id" not in det_data:
                            det_data["mail_id"] = mail_id
                        if not det_data.get("subject") and latest.get("subject"):
                            det_data["subject"] = latest["subject"]
                        if not det_data.get("time") and latest.get("time"):
                            det_data["time"] = latest["time"]
                        det_snap = parse_mail_response("application/json", json.dumps(det_data, ensure_ascii=False))
                        if not det_snap.is_empty:
                            self._tempmail_detail_cache[cache_key] = det_snap
                            if len(self._tempmail_detail_cache) > 200:
                                self._tempmail_detail_cache.clear()
                            return det_snap
            except Exception:
                pass
        return list_snap

    async def fetch_snapshot(self, mail_url: str) -> MailSnapshot:
        # Mail API endpoints are queried directly without routing through browser proxies for reliability.
        tm_target = resolve_tempmail_plus_target(mail_url)
        cached_api = self._resolved_endpoints.get(mail_url)
        async with httpx.AsyncClient(timeout=self.timeout_sec, follow_redirects=True, trust_env=False) as client:
            if tm_target:
                origin, email, epin = tm_target
                return await self._fetch_tempmail_plus(client, origin, email, epin)

            if cached_api:
                resp = await client.get(
                    cached_api,
                    headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
                )
                if resp.status_code < 500 or "application/json" in resp.headers.get("content-type", "").lower():
                    return parse_mail_response(resp.headers.get("content-type", ""), resp.text)
                resp.raise_for_status()

            resp = await client.get(mail_url, headers={"User-Agent": "Mozilla/5.0"})
            resp.raise_for_status()
            ct = resp.headers.get("content-type", "")
            text = resp.text

            # Auto-detect SPA mailbox pages (e.g. `/a/<token>`) that fetch JSON from `/api/v1/code/<token>?format=json`
            if "application/json" not in ct.lower() and not text.lstrip().startswith("{"):
                spa_api = resolve_spa_code_endpoint(str(resp.url), text) or resolve_spa_code_endpoint(mail_url, text)
                if spa_api:
                    self._resolved_endpoints[mail_url] = spa_api
                    api_resp = await client.get(
                        spa_api,
                        headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
                    )
                    api_ct = api_resp.headers.get("content-type", "")
                    if api_resp.status_code < 500 or "application/json" in api_ct.lower():
                        return parse_mail_response(api_ct, api_resp.text)
                    api_resp.raise_for_status()

            return parse_mail_response(ct, text)

    async def wait_for_new_code(
        self,
        mail_url: str,
        baseline: MailSnapshot | None,
        timeout_sec: int = 75,
        interval_sec: int = 3,
        cancel_event: asyncio.Event | None = None,
        exclude_codes: set[str] | None = None,
    ) -> tuple[str | None, MailSnapshot | None]:
        """Poll until a fresh verification code arrives that differs from `baseline` and `exclude_codes`."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_sec
        last_snap: MailSnapshot | None = baseline

        while loop.time() < deadline:
            if cancel_event and cancel_event.is_set():
                return None, last_snap
            await asyncio.sleep(interval_sec)
            try:
                snap = await self.fetch_snapshot(mail_url)
                last_snap = snap
            except Exception:
                continue

            if snap.is_invalid_mailbox:
                return None, snap

            if not snap.code:
                continue

            if exclude_codes and snap.code in exclude_codes:
                continue

            if baseline is None or baseline.is_empty:
                return snap.code, snap

            # Fresh if fingerprint changed OR timestamp changed OR code changed
            if (
                snap.fingerprint != baseline.fingerprint
                or (snap.timestamp and snap.timestamp != baseline.timestamp)
                or (snap.code != baseline.code)
            ):
                return snap.code, snap

        return None, last_snap
