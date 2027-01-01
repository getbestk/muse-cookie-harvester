from __future__ import annotations

import asyncio
import hashlib
import html
import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

import httpx

if TYPE_CHECKING:
    from .db import Database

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

CACHE_BUSTER_PARAMS = frozenset({"_", "_t", "t", "ts", "timestamp", "cb", "cachebuster", "rand", "r", "nocache"})
IGNORED_XHR_SUBSTRINGS = (
    "__ip_inspect",
    "analytics",
    "telemetry",
    "metrics",
    "beacon",
    "sentry",
    "gtag",
    "doubleclick",
    "manifest.json",
    "/i18n/",
    "/locales/",
    "/static/",
    "favicon",
)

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

MAILBOX_GATE_TEXT_HINTS = (
    "just a moment",
    "checking your browser before accessing",
    "verify you are human",
    "verify you're human",
    "confirm you are human",
    "complete the captcha",
    "please complete the security check",
    "attention required! | cloudflare",
    "ray id:",
    "请输入提取密码",
    "请输入访问密码",
    "enter password to access",
    "password required to view",
)

MAILBOX_GATE_IFRAME_HINTS = (
    "challenges.cloudflare.com",
    "turnstile",
    "hcaptcha.com",
    "arkoselabs",
    "funcaptcha",
    "recaptcha/api2/anchor",
    "recaptcha/api2/bframe",
)

MAIL_JSON_SCHEMA_KEYS = frozenset(
    {
        "mail_list",
        "messages",
        "mails",
        "inbox",
        "received_at",
        "sent_at",
        "from_mail",
        "subject",
        "code",
        "audit_receipt",
    }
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
    is_gated: bool = False
    gate_reason: str = ""
    resolved_via: str = ""
    learned_template: str = ""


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


def extract_mail_variables(mail_url: str, email: str = "") -> dict[str, str]:
    """Extract normalized `{email}` and `{token}` variables from a Mailbox Link."""
    parts = urlsplit(mail_url)
    qs_pairs = parse_qsl(parts.query, keep_blank_values=True)
    qs_map = {k.lower(): v.strip() for k, v in qs_pairs if v.strip()}

    found_email = email.strip()
    if not found_email:
        for key in ("email", "e", "account", "addr", "user", "u"):
            val = qs_map.get(key, "")
            if val and EMAIL_IN_STR_RE.fullmatch(val):
                found_email = val
                break
    if not found_email:
        for raw_part in (unquote(parts.query), unquote(parts.path), unquote(parts.fragment)):
            m = EMAIL_IN_STR_RE.search(raw_part)
            if m:
                found_email = m.group(0)
                break

    found_token = ""
    for key in ("token", "id", "key", "code", "u", "email", "addr"):
        val = qs_map.get(key, "")
        if len(val) >= 4:
            found_token = val
            break
    if not found_token and parts.path:
        segs = [unquote(s).strip() for s in parts.path.split("/") if s.strip()]
        if segs:
            last = segs[-1]
            if len(last) >= 4 and not last.lower().endswith((".html", ".htm", ".php")) and last.lower() not in ("en", "zh", "cn", "inbox", "mail"):
                found_token = last
    if not found_token and parts.fragment:
        frag = unquote(parts.fragment).lstrip("!#/? ").strip()
        if len(frag) >= 4:
            found_token = frag
    if not found_token and found_email:
        found_token = found_email

    variables: dict[str, str] = {}
    if found_email:
        variables["email"] = found_email
        variables["email_encoded"] = quote(found_email, safe="")
    if found_token:
        variables["token"] = found_token
        variables["token_encoded"] = quote(found_token, safe="")
    return variables


def generalize_xhr_url(xhr_url: str, mail_url: str, email: str = "") -> str | None:
    """Convert a concrete sniffed XHR URL into a domain-reusable `{email}`/`{token}` URL template.

    Returns `None` if no per-account variable is present in the XHR URL.
    """
    parts = urlsplit(xhr_url)
    if not parts.scheme or not parts.netloc:
        return None

    # Strip pure numeric cache-buster query parameters
    if parts.query:
        kept: list[tuple[str, str]] = []
        for k, v in parse_qsl(parts.query, keep_blank_values=True):
            if k.lower() in CACHE_BUSTER_PARAMS and re.fullmatch(r"[\d.]+", v):
                continue
            kept.append((k, v))
        clean_query = urlencode(kept, doseq=True)
    else:
        clean_query = ""
    candidate = urlunsplit((parts.scheme, parts.netloc, parts.path, clean_query, ""))

    variables = extract_mail_variables(mail_url, email)
    replaced = False

    # Replace longer/encoded forms first to avoid partial corruption
    ordered_pairs: list[tuple[str, str]] = []
    if "email" in variables:
        ordered_pairs.append((variables["email_encoded"], "{email_encoded}"))
        ordered_pairs.append((variables["email"], "{email}"))
    if "token" in variables and variables["token"] != variables.get("email"):
        ordered_pairs.append((variables["token_encoded"], "{token_encoded}"))
        ordered_pairs.append((variables["token"], "{token}"))

    # Deduplicate by value while keeping longest match first
    seen_vals: set[str] = set()
    unique_pairs: list[tuple[str, str]] = []
    for val, placeholder in sorted(ordered_pairs, key=lambda kv: len(kv[0]), reverse=True):
        if len(val) < 4 or val in seen_vals:
            continue
        seen_vals.add(val)
        unique_pairs.append((val, placeholder))

    out = candidate
    for val, placeholder in unique_pairs:
        if val in out:
            out = out.replace(val, placeholder)
            replaced = True
        elif val.lower() in out.lower():
            out = re.sub(re.escape(val), placeholder, out, flags=re.IGNORECASE)
            replaced = True

    return out if replaced else None


def render_url_template(template: str, mail_url: str, email: str = "") -> str | None:
    """Render a learned `{email}`/`{token}` URL template for a specific Mailbox Link."""
    if not template:
        return None
    variables = extract_mail_variables(mail_url, email)
    out = template
    for placeholder in ("{email_encoded}", "{email}", "{token_encoded}", "{token}"):
        if placeholder in out:
            key = placeholder.strip("{}")
            val = variables.get(key)
            if not val:
                return None
            out = out.replace(placeholder, val)
    return out


def looks_like_js_shell(content_type: str, body: str, snap: MailSnapshot) -> bool:
    """Return True when an HTTP response is an HTML SPA shell that likely needs browser rendering."""
    if snap.code or snap.subject or snap.is_suspended_notice or snap.is_invalid_mailbox:
        return False
    ct = (content_type or "").lower()
    low_body = (body or "").lower()
    if "application/json" in ct or body.lstrip().startswith("{"):
        return False
    if "html" not in ct and "<html" not in low_body and "<!doctype" not in low_body:
        return False
    return "<script" in low_body


def detect_mailbox_gate(
    url: str,
    title: str,
    text: str,
    iframes: list[str],
    has_pwd_input: bool = False,
) -> str | None:
    """Detect CAPTCHA, Cloudflare Turnstile, or password/auth walls on a mailbox provider page."""
    low_url = (url or "").lower()
    low_title = (title or "").lower()
    low_text = (text or "").lower()
    combined = f"{low_title}\n{low_text}"

    if any(k in low_url for k in ("cdn-cgi/challenge", "/captcha", "challenges.cloudflare.com")):
        return f"接码页跳转到人机验证 ({url})"

    for src in iframes:
        s = (src or "").lower()
        for hint in MAILBOX_GATE_IFRAME_HINTS:
            if hint in s:
                return f"接码页包含人机验证组件 ({hint})"

    for hint in MAILBOX_GATE_TEXT_HINTS:
        if hint in combined:
            return f"接码页触发验证或鉴权墙 ({hint})"

    if has_pwd_input:
        return "接码页要求输入访问密码或登录鉴权"

    return None


def score_sniffed_response(xhr_url: str, content_type: str, body: str) -> tuple[int, MailSnapshot | None]:
    """Score a sniffed network response to identify genuine mailbox API payloads."""
    low_url = (xhr_url or "").lower()
    if any(bad in low_url for bad in IGNORED_XHR_SUBSTRINGS):
        return 0, None
    if not body or len(body) > 500_000:
        return 0, None

    ct = (content_type or "").lower()
    stripped = body.lstrip()
    is_json = "application/json" in ct or stripped.startswith("{") or stripped.startswith("[")
    if not is_json:
        return 0, None

    # Handle top-level JSON list of mail objects cleanly by wrapping
    parse_body = body
    if stripped.startswith("["):
        try:
            arr = json.loads(body)
            if isinstance(arr, list) and (not arr or isinstance(arr[0], dict)):
                parse_body = json.dumps({"messages": arr}, ensure_ascii=False)
            else:
                return 0, None
        except Exception:
            return 0, None

    snap = parse_mail_response("application/json", parse_body)
    score = 0
    if snap.code:
        score += 100
    if snap.is_invalid_mailbox or snap.is_suspended_notice:
        score += 60
    if snap.subject:
        score += 40
        low_sub = snap.subject.lower()
        if any(k in low_sub for k in ("meta", "muse", "code", "login", "verify", "验证码")):
            score += 25

    try:
        raw_obj = json.loads(parse_body)
        if isinstance(raw_obj, dict):
            keys = set(raw_obj.keys())
            inner = raw_obj.get("data")
            if isinstance(inner, dict):
                keys |= set(inner.keys())
            if keys & MAIL_JSON_SCHEMA_KEYS:
                score += 30
            status_val = str((inner if isinstance(inner, dict) else raw_obj).get("status") or "").lower()
            if status_val in ("ok", "waiting", "invalid"):
                score += 20
    except Exception:
        pass

    return score, snap


def resolve_spa_code_endpoint(mail_url: str, html_body: str) -> str | None:
    """Detect SPA mailbox viewer HTML referencing `/api/v1/code/` and return its JSON API URL."""
    if not html_body or "/api/v1/code/" not in html_body:
        return None

    parts = urlsplit(mail_url)
    if not parts.scheme or not parts.netloc:
        return None

    qs = dict(parse_qsl(parts.query, keep_blank_values=True))
    token = ""
    for key in ("id", "token", "u", "email"):
        val = (qs.get(key) or "").strip()
        if val:
            token = val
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
    """Detect `tempmail.plus` mailbox URLs and return `(origin, email, epin)`."""
    parts = urlsplit(mail_url)
    host = (parts.hostname or "").lower()
    if host != "tempmail.plus" and not host.endswith(".tempmail.plus"):
        return None
    if not parts.scheme or not parts.netloc:
        return None

    qs = dict(parse_qsl(parts.query, keep_blank_values=True))
    epin = (qs.get("epin") or "").strip()

    email = ""
    for key in ("email", "e", "account", "addr"):
        val = (qs.get(key) or "").strip()
        if val and EMAIL_IN_STR_RE.fullmatch(val):
            email = val
            break

    if not email and parts.query:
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
                msg: dict[str, Any] = data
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

    # XMmail / generic HTML parsing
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
    """Three-tier universal Mailbox Resolver (L1 HTTP -> L2 Browser XHR/DOM -> L3 Learned Rules)."""

    def __init__(self, timeout_sec: float = 15.0, db: Database | None = None) -> None:
        self.timeout_sec = timeout_sec
        self.db = db
        self._resolved_endpoints: dict[str, str] = {}
        self._tempmail_detail_cache: dict[tuple[str, str], MailSnapshot] = {}
        self._memory_rules: dict[str, dict[str, Any]] = {}
        self._browser_sem = asyncio.Semaphore(2)

    async def _get_rule(self, host: str) -> dict[str, Any] | None:
        key = host.strip().lower()
        if not key:
            return None
        if self.db is not None:
            try:
                rule = await self.db.get_mail_rule(key)
                if rule:
                    return rule
            except Exception:
                pass
        return self._memory_rules.get(key)

    async def _save_rule(self, host: str, mode: str, url_template: str = "", sample_url: str = "") -> None:
        key = host.strip().lower()
        if not key:
            return
        entry = {"host": key, "mode": mode, "url_template": url_template, "sample_url": sample_url, "fail_count": 0}
        self._memory_rules[key] = entry
        if self.db is not None:
            try:
                await self.db.upsert_mail_rule(key, mode=mode, url_template=url_template, sample_url=sample_url)
            except Exception:
                pass

    async def _fail_rule(self, host: str) -> None:
        key = host.strip().lower()
        if not key:
            return
        if self.db is not None:
            try:
                deleted = await self.db.record_mail_rule_failure(key, max_failures=2)
                if deleted:
                    self._memory_rules.pop(key, None)
                return
            except Exception:
                pass
        mem = self._memory_rules.get(key)
        if mem:
            mem["fail_count"] = int(mem.get("fail_count") or 0) + 1
            if mem["fail_count"] >= 2:
                self._memory_rules.pop(key, None)

    async def has_learned_rule(self, mail_url: str) -> bool:
        host = (urlsplit(mail_url).hostname or "").lower()
        if not host:
            return False
        if resolve_tempmail_plus_target(mail_url) is not None or mail_url in self._resolved_endpoints:
            return True
        return (await self._get_rule(host)) is not None

    async def _http_get_with_fallback(
        self,
        url: str,
        headers: dict[str, str],
        proxy_url: str | None = None,
    ) -> httpx.Response:
        """Fetch URL directly first; fall back to `proxy_url` on network/timeout errors."""
        direct_timeout = min(self.timeout_sec, 12.0) if proxy_url else self.timeout_sec
        try:
            async with httpx.AsyncClient(timeout=direct_timeout, follow_redirects=True, trust_env=False) as client:
                return await client.get(url, headers=headers)
        except (httpx.TransportError, httpx.TimeoutException):
            if not proxy_url:
                raise
        async with httpx.AsyncClient(
            proxy=proxy_url,
            timeout=self.timeout_sec,
            follow_redirects=True,
            trust_env=False,
        ) as client:
            return await client.get(url, headers=headers)

    async def _fetch_tempmail_plus(
        self,
        origin: str,
        email: str,
        epin: str,
        proxy_url: str | None = None,
    ) -> MailSnapshot:
        q_email = quote(email, safe="")
        q_epin = quote(epin, safe="")
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "application/json",
            "Referer": f"{origin}/en/",
        }
        list_url = f"{origin}/api/mails?email={q_email}&limit=10&epin={q_epin}"
        resp = await self._http_get_with_fallback(list_url, headers=headers, proxy_url=proxy_url)
        resp.raise_for_status()
        data = resp.json()
        mail_list = data.get("mail_list") if isinstance(data, dict) else None
        if not isinstance(mail_list, list) or not mail_list:
            return MailSnapshot(is_empty=True, fingerprint="empty", resolved_via="l1_tempmail_plus")

        latest = mail_list[0]
        mail_id = str(latest.get("mail_id") or data.get("first_id") or "").strip()
        cache_key = (email.lower(), mail_id)
        if mail_id and cache_key in self._tempmail_detail_cache:
            return self._tempmail_detail_cache[cache_key]

        list_snap = parse_mail_response("application/json", resp.text)
        list_snap.resolved_via = "l1_tempmail_plus"
        if mail_id:
            try:
                det_url = f"{origin}/api/mails/{quote(mail_id, safe='')}?email={q_email}&epin={q_epin}"
                det_resp = await self._http_get_with_fallback(det_url, headers=headers, proxy_url=proxy_url)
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
                        det_snap.resolved_via = "l1_tempmail_plus"
                        if not det_snap.is_empty:
                            self._tempmail_detail_cache[cache_key] = det_snap
                            if len(self._tempmail_detail_cache) > 200:
                                self._tempmail_detail_cache.clear()
                            return det_snap
            except Exception:
                pass
        return list_snap

    async def _try_replay_template(
        self,
        template: str,
        mail_url: str,
        email: str,
        proxy_url: str | None = None,
    ) -> MailSnapshot | None:
        target = render_url_template(template, mail_url, email)
        if not target:
            return None
        try:
            resp = await self._http_get_with_fallback(
                target,
                headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
                proxy_url=proxy_url,
            )
            ct = resp.headers.get("content-type", "")
            if resp.status_code >= 500 and "application/json" not in ct.lower():
                return None
            score, snap = score_sniffed_response(target, ct, resp.text)
            if snap is not None and score >= 20:
                snap.resolved_via = "l3_learned_rule"
                return snap
        except Exception:
            return None
        return None

    async def _fetch_via_browser_sniffer(
        self,
        mail_url: str,
        email: str = "",
        proxy_url: str | None = None,
        browser_channel: str = "chrome",
    ) -> MailSnapshot:
        """L2 fallback: headless Patchright render + XHR sniffing + Mailbox Gate detection."""
        from patchright.async_api import async_playwright

        host = (urlsplit(mail_url).hostname or "").lower()
        proxy_attempts: list[str | None] = [None]
        if proxy_url:
            proxy_attempts.append(proxy_url)

        async with self._browser_sem:
            last_err: Exception | None = None
            for active_proxy in proxy_attempts:
                browser = None
                captured: list[tuple[int, str, MailSnapshot]] = []
                pending_reads: list[asyncio.Task[None]] = []
                try:
                    async with async_playwright() as p:
                        channels = [browser_channel] if browser_channel in ("chrome", "msedge") else []
                        for fb in ("chrome", "msedge", ""):
                            if fb not in channels:
                                channels.append(fb)
                        for ch in channels:
                            try:
                                kwargs: dict[str, Any] = {
                                    "headless": True,
                                    "args": ["--no-first-run", "--no-default-browser-check"],
                                }
                                if ch:
                                    kwargs["channel"] = ch
                                if active_proxy:
                                    kwargs["proxy"] = {"server": active_proxy}
                                browser = await p.chromium.launch(**kwargs)
                                break
                            except Exception as exc:
                                last_err = exc
                                continue
                        if browser is None:
                            assert last_err is not None
                            raise last_err

                        ctx = await browser.new_context(viewport={"width": 1280, "height": 800})
                        page = await ctx.new_page()

                        def _on_response(
                            resp: Any,
                            _captured: list[tuple[int, str, MailSnapshot]] = captured,
                            _pending: list[asyncio.Task[None]] = pending_reads,
                        ) -> None:
                            async def _inspect() -> None:
                                try:
                                    if resp.status >= 500:
                                        return
                                    ct = (resp.headers.get("content-type") or "").lower()
                                    if "application/json" not in ct and "text/plain" not in ct:
                                        return
                                    body = await resp.text()
                                    sc, snap = score_sniffed_response(resp.url, ct, body)
                                    if snap is not None and sc >= 20:
                                        _captured.append((sc, resp.url, snap))
                                except Exception:
                                    pass

                            _pending.append(asyncio.create_task(_inspect()))

                        page.on("response", _on_response)
                        await page.goto(mail_url, wait_until="domcontentloaded", timeout=22000)
                        await page.wait_for_timeout(3000)
                        if pending_reads:
                            await asyncio.gather(*pending_reads, return_exceptions=True)
                            pending_reads.clear()

                        # Inspect rendered page for Mailbox Gate (CAPTCHA / Turnstile / password wall)
                        dom_info = await page.evaluate(
                            """() => {
                                const isVis = (el) => {
                                    if (!el) return false;
                                    const s = getComputedStyle(el);
                                    if (s.display === 'none' || s.visibility === 'hidden' || s.opacity === '0') return false;
                                    const r = el.getBoundingClientRect();
                                    return r.width > 0 && r.height > 0;
                                };
                                const text = (document.body ? document.body.innerText : '').slice(0, 4000);
                                const iframes = Array.from(document.querySelectorAll('iframe'))
                                    .filter(isVis)
                                    .map(f => (f.src || f.title || '').toLowerCase());
                                const hasPwd = Array.from(document.querySelectorAll('input[type="password"]')).some(isVis);
                                return { text, iframes, hasPwd };
                            }"""
                        )
                        title = await page.title()
                        gate = detect_mailbox_gate(
                            url=page.url,
                            title=title,
                            text=dom_info.get("text") or "",
                            iframes=dom_info.get("iframes") or [],
                            has_pwd_input=bool(dom_info.get("hasPwd")),
                        )
                        if gate:
                            return MailSnapshot(
                                is_empty=True,
                                is_gated=True,
                                gate_reason=gate,
                                resolved_via="mailbox_gate",
                                fingerprint=f"gate:{gate[:40]}",
                            )

                        # If no code captured yet, safely interact with non-gate UI controls (notice modals, refresh, Meta inbox row)
                        best_score = max((c[0] for c in captured), default=0)
                        if best_score < 100:
                            for sel in (
                                'input[type="checkbox"]:visible',
                                'button:has-text("已知晓")',
                                'button:has-text("我知道了")',
                                'button:has-text("立即获取")',
                                'button:has-text("I understand")',
                                'button:has-text("Refresh")',
                                'button:has-text("立即刷新")',
                                'button:has-text("刷新")',
                                'tr:has-text("Meta")',
                                'li:has-text("Meta")',
                                'div[role="button"]:has-text("Meta")',
                                'a:has-text("Use code")',
                            ):
                                try:
                                    loc = page.locator(sel)
                                    if await loc.count() > 0 and await loc.first.is_visible() and await loc.first.is_enabled():
                                        await loc.first.click(timeout=1500)
                                        await page.wait_for_timeout(700)
                                except Exception:
                                    continue

                            await page.wait_for_timeout(1500)
                            if pending_reads:
                                await asyncio.gather(*pending_reads, return_exceptions=True)
                                pending_reads.clear()

                        # Pick highest-scoring sniffed XHR response
                        if captured:
                            captured.sort(key=lambda item: item[0], reverse=True)
                            _top_score, top_url, top_snap = captured[0]
                            top_snap.resolved_via = "l2_xhr_sniff"

                            template = generalize_xhr_url(top_url, mail_url, email)
                            if template and host:
                                replay = await self._try_replay_template(template, mail_url, email, proxy_url=active_proxy)
                                if replay is not None:
                                    await self._save_rule(host, mode="http_template", url_template=template, sample_url=mail_url)
                                    top_snap.learned_template = template
                                else:
                                    await self._save_rule(host, mode="browser_dom", url_template="", sample_url=mail_url)
                            return top_snap

                        # Fallback: extract code / suspension notice from rendered DOM text
                        rendered_text = await page.evaluate("() => (document.body ? document.body.innerText : '').slice(0, 4000)")
                        rendered_text = re.sub(r"\s+", " ", rendered_text or "").strip()
                        code = extract_code_from_text("", rendered_text)
                        low_text = rendered_text.lower()
                        is_susp = any(h in low_text for h in SUSPENDED_HINTS)
                        fp = hashlib.sha256(f"dom|{code}|{rendered_text[:300]}".encode()).hexdigest()[:16]
                        snap = MailSnapshot(
                            subject=title or "",
                            body_text=rendered_text[:2000],
                            code=code,
                            fingerprint=fp,
                            is_suspended_notice=is_susp,
                            is_empty=not (code or is_susp),
                            resolved_via="l2_browser_dom",
                        )
                        if (code or is_susp) and host:
                            await self._save_rule(host, mode="browser_dom", url_template="", sample_url=mail_url)
                        return snap
                except Exception as exc:
                    last_err = exc
                    continue
                finally:
                    if browser is not None:
                        try:
                            await browser.close()
                        except Exception:
                            pass
            if last_err is not None:
                raise last_err
        return MailSnapshot(is_empty=True, fingerprint="empty", resolved_via="l2_browser_dom")

    async def fetch_snapshot(
        self,
        mail_url: str,
        *,
        email: str = "",
        proxy_url: str | None = None,
        allow_browser: bool = False,
        browser_channel: str = "chrome",
    ) -> MailSnapshot:
        """Fetch the latest MailSnapshot using L3 learned rule -> L1 fast HTTP -> L2 browser XHR/DOM."""
        host = (urlsplit(mail_url).hostname or "").lower()

        # Built-in fast path 1: tempmail.plus
        tm_target = resolve_tempmail_plus_target(mail_url)
        if tm_target:
            origin, tm_email, epin = tm_target
            return await self._fetch_tempmail_plus(origin, tm_email, epin, proxy_url=proxy_url)

        # L3 fast path: persisted / cached domain-level Learned Endpoint Rule
        rule = await self._get_rule(host)
        if rule and rule.get("mode") == "http_template" and rule.get("url_template"):
            replayed = await self._try_replay_template(
                rule["url_template"],
                mail_url=mail_url,
                email=email,
                proxy_url=proxy_url,
            )
            if replayed is not None:
                return replayed
            await self._fail_rule(host)
        elif rule and rule.get("mode") == "browser_dom" and allow_browser:
            return await self._fetch_via_browser_sniffer(
                mail_url,
                email=email,
                proxy_url=proxy_url,
                browser_channel=browser_channel,
            )

        # Built-in fast path 2: cached SPA JSON endpoint (e.g. `/api/v1/code/...`)
        cached_api = self._resolved_endpoints.get(mail_url)
        if cached_api:
            resp = await self._http_get_with_fallback(
                cached_api,
                headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
                proxy_url=proxy_url,
            )
            if resp.status_code < 500 or "application/json" in resp.headers.get("content-type", "").lower():
                snap = parse_mail_response(resp.headers.get("content-type", ""), resp.text)
                snap.resolved_via = "l1_spa_known"
                return snap
            resp.raise_for_status()

        # L1 fast HTTP fetch
        resp = await self._http_get_with_fallback(
            mail_url,
            headers={"User-Agent": "Mozilla/5.0"},
            proxy_url=proxy_url,
        )
        resp.raise_for_status()
        ct = resp.headers.get("content-type", "")
        text = resp.text

        # Built-in SPA `/a/<token>` -> `/api/v1/code/<token>?format=json`
        if "application/json" not in ct.lower() and not text.lstrip().startswith("{"):
            spa_api = resolve_spa_code_endpoint(str(resp.url), text) or resolve_spa_code_endpoint(mail_url, text)
            if spa_api:
                self._resolved_endpoints[mail_url] = spa_api
                api_resp = await self._http_get_with_fallback(
                    spa_api,
                    headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
                    proxy_url=proxy_url,
                )
                api_ct = api_resp.headers.get("content-type", "")
                if api_resp.status_code < 500 or "application/json" in api_ct.lower():
                    snap = parse_mail_response(api_ct, api_resp.text)
                    snap.resolved_via = "l1_spa_known"
                    return snap
                api_resp.raise_for_status()

        snap = parse_mail_response(ct, text)
        snap.resolved_via = "l1_http"

        # L2 on-demand headless browser + XHR sniffing fallback for unknown JS SPA sites
        if allow_browser and looks_like_js_shell(ct, text, snap):
            return await self._fetch_via_browser_sniffer(
                mail_url,
                email=email,
                proxy_url=proxy_url,
                browser_channel=browser_channel,
            )

        return snap

    async def wait_for_new_code(
        self,
        mail_url: str,
        baseline: MailSnapshot | None,
        timeout_sec: int = 75,
        interval_sec: int = 3,
        cancel_event: asyncio.Event | None = None,
        exclude_codes: set[str] | None = None,
        *,
        email: str = "",
        proxy_url: str | None = None,
        allow_browser: bool = True,
        browser_channel: str = "chrome",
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
                snap = await self.fetch_snapshot(
                    mail_url,
                    email=email,
                    proxy_url=proxy_url,
                    allow_browser=allow_browser,
                    browser_channel=browser_channel,
                )
                last_snap = snap
            except Exception:
                continue

            if snap.is_invalid_mailbox or snap.is_gated:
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
