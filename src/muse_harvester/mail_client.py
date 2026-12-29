from __future__ import annotations

import asyncio
import hashlib
import html
import re
from dataclasses import dataclass

import httpx

SUBJECT_RE = re.compile(r'<div[^>]*class="mail-subject"[^>]*>(.*?)</div>', re.S | re.I)
SENDER_RE = re.compile(r'<div[^>]*class="sender-address"[^>]*>(.*?)</div>', re.S | re.I)
TIME_RE = re.compile(
    r'<span[^>]*class="meta-label"[^>]*>\s*(?:时间|Time)[:：]?\s*</span>\s*<span[^>]*class="meta-value"[^>]*>(.*?)</span>',
    re.S | re.I,
)
MAIL_BODY_START_RE = re.compile(r'<div[^>]*class="mail-content"[^>]*>', re.S | re.I)

# High-precision patterns for Meta / Muse login verification codes
CODE_PATTERNS = (
    re.compile(r"(?:use\s+code|login\s+code|verification\s+code|security\s+code|confirm(?:ation)?\s+code|验证码)[^\d]{0,20}(\d{6})\b", re.I),
    re.compile(r"\b(\d{6})\s+(?:to\s+log\s+in|is\s+your\s+(?:meta|muse|login|verification)\s+code)", re.I),
    re.compile(r"(?:code|代码)\s*[:：]?\s*(\d{6})\b", re.I),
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
    # Fallback: standalone 6-digit code in subject or short body
    m = re.search(r"\b(\d{6})\b", subject or "")
    if m:
        return m.group(1)
    return None


def parse_mail_response(content_type: str, body: str) -> MailSnapshot:
    """Parse XMmail HTML or JSON/plain-text mail API response into a MailSnapshot."""
    if not body or not body.strip():
        return MailSnapshot(is_empty=True, fingerprint="empty")

    ct = (content_type or "").lower()
    if "application/json" in ct or body.lstrip().startswith("{"):
        try:
            import json

            data = json.loads(body)
            if isinstance(data, dict):
                # Support common JSON mail API shapes
                msg = data
                for list_key in ("messages", "mails", "data", "items"):
                    val = data.get(list_key)
                    if isinstance(val, list) and val:
                        msg = val[0]
                        break
                    if isinstance(val, dict):
                        msg = val
                        break
                subject = str(msg.get("subject") or msg.get("title") or "")
                sender = str(msg.get("from") or msg.get("sender") or "")
                ts = str(msg.get("date") or msg.get("time") or msg.get("created_at") or msg.get("received_at") or "")
                raw_content = str(msg.get("text") or msg.get("body") or msg.get("html") or msg.get("content") or "")
                body_text = _strip_html(raw_content) if "<" in raw_content else raw_content.strip()
                code = str(msg.get("code") or "") or extract_code_from_text(subject, body_text)
                if code and not re.fullmatch(r"\d{6}", code):
                    code = extract_code_from_text(subject, body_text)
                fp = hashlib.sha256(f"{ts}|{subject}|{code}|{body_text[:200]}".encode()).hexdigest()[:16]
                combined = f"{subject} {body_text}".lower()
                return MailSnapshot(
                    subject=subject,
                    sender=sender,
                    timestamp=ts,
                    body_text=body_text[:2000],
                    code=code,
                    fingerprint=fp,
                    is_suspended_notice=any(h in combined for h in SUSPENDED_HINTS),
                    is_empty=not (subject or body_text),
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

    async def fetch_snapshot(self, mail_url: str) -> MailSnapshot:
        # Mail API endpoints are queried directly without routing through browser proxies for reliability.
        async with httpx.AsyncClient(timeout=self.timeout_sec, follow_redirects=True, trust_env=False) as client:
            resp = await client.get(mail_url, headers={"User-Agent": "Mozilla/5.0"})
            resp.raise_for_status()
            return parse_mail_response(resp.headers.get("content-type", ""), resp.text)

    async def wait_for_new_code(
        self,
        mail_url: str,
        baseline: MailSnapshot | None,
        timeout_sec: int = 75,
        interval_sec: int = 3,
        cancel_event: asyncio.Event | None = None,
    ) -> tuple[str | None, MailSnapshot | None]:
        """Poll until a fresh verification code arrives that differs from `baseline`."""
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

            if not snap.code:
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
