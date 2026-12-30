from __future__ import annotations

import json
import re
from typing import Any

from .models import AccountStatus, ParsedAccount

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
SEP_RE = re.compile(r"-{2,}")
CJK_RE = re.compile(r"[\u4e00-\u9fff\u3000\u3001-\u303f\uff00-\uffef]")

EMAIL_LABEL_RE = re.compile(
    r"^(?:账号|帐号|邮箱|账号邮箱|登录邮箱|email|e-mail|mail|account|user(?:name)?)\s*(?:\([^)]*\)|（[^）]*）)?\s*[:：]\s*",
    re.IGNORECASE,
)
PASSWORD_LABEL_RE = re.compile(
    r"^(?:密码|口令|登录密码|账号密码|password|passwd|pwd|pass)\s*(?:\([^)]*\)|（[^）]*）)?\s*[:：]\s*",
    re.IGNORECASE,
)
URL_LABEL_RE = re.compile(
    r"^(?:备用验证码网址|验证码网址|验证码链接|接码网址|接码链接|邮箱链接|收码链接|取码链接|mail[_\s]?url|otp[_\s]?url|code[_\s]?url|verify[_\s]?url|url|link)\s*(?:\([^)]*\)|（[^）]*）)?\s*[:：]\s*",
    re.IGNORECASE,
)
GENERIC_URL_PREFIX_RE = re.compile(r"^[^/\s]+?[:：]\s*(https?://\S+)$", re.IGNORECASE)

KNOWN_STATUS_VALUES = frozenset(s.value for s in AccountStatus)


def _try_parse_cookies(raw: str) -> list[dict[str, Any]] | None:
    s = raw.strip()
    if not s.startswith("["):
        return None
    try:
        parsed = json.loads(s)
        if isinstance(parsed, list) and all(isinstance(x, dict) and "name" in x for x in parsed):
            return parsed
    except json.JSONDecodeError:
        return None
    return None


def _extract_embedded_cookie_json(line: str) -> tuple[str, list[dict[str, Any]] | None]:
    """Extract a JSON cookie array segment delimited by `-{2,}`, `|`, or `\\t`, preserving `--` inside values."""
    decoder = json.JSONDecoder()
    for match in re.finditer(r"(?:-{2,}|\||\t)\s*(?=\[\s*\{)", line):
        json_start = match.end()
        try:
            obj, rel_end = decoder.raw_decode(line[json_start:])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, list) and obj and all(isinstance(x, dict) and "name" in x for x in obj):
            json_end = json_start + rel_end
            remainder = line[: match.start()] + line[json_end:]
            return remainder, obj
    return line, None


def _clean_email(token: str) -> str:
    return EMAIL_LABEL_RE.sub("", token.strip()).strip()


def _extract_url(token: str) -> str | None:
    s = URL_LABEL_RE.sub("", token.strip()).strip()
    if URL_RE.match(s):
        return s
    m = GENERIC_URL_PREFIX_RE.match(token.strip())
    if m and URL_RE.match(m.group(1)):
        return m.group(1)
    return None


def _is_valid_password_candidate(raw: str) -> str | None:
    s = PASSWORD_LABEL_RE.sub("", raw.strip()).strip()
    if not s:
        return None
    if len(s) < 4 or len(s) > 128:
        return None
    if URL_RE.match(s) or s.startswith("[") or s.startswith("【"):
        return None
    if s.lower() in KNOWN_STATUS_VALUES:
        return None
    if any(ch.isspace() for ch in s):
        return None
    if CJK_RE.search(s):
        return None
    return s


def _split_line_parts(line: str) -> list[str]:
    """Split a line by `-{2,}` first; fall back to `\\t`, `|`, or single `:` when no `-{2,}` exists."""
    if SEP_RE.search(line):
        return [p.strip() for p in SEP_RE.split(line) if p.strip()]
    if "\t" in line:
        return [p.strip() for p in line.split("\t") if p.strip()]
    if "|" in line:
        return [p.strip() for p in line.split("|") if p.strip()]
    # Single colon fallback (e.g., `email:password`), avoiding splitting URLs like `https://...`
    cleaned = EMAIL_LABEL_RE.sub("", line).strip()
    if ":" in cleaned and "://" not in cleaned:
        left, right = cleaned.split(":", 1)
        left, right = left.strip(), right.strip()
        if left and right:
            return [left, right]
    return [line.strip()]


def parse_accounts_text(text: str, source_file: str = "") -> tuple[list[ParsedAccount], int]:
    """Parse account lines supporting mail-only, password-only, and hybrid credentials.

    Supported formats:
    - `email----mail_url[----cookies_json]`
    - `email----password[----cookies_json]`
    - `email----password----mail_url[----cookies_json][----【tutorial】]`
    - `email----mail_url----password[----cookies_json]`
    - Labeled columns such as `账号：...----密码：...----备用验证码网址(...)：https://...----【...】`
    - Single-delimiter password/hybrid lines: `email:password`, `email|password`, `email\\tpassword`
    - Re-importing exported `failed_txt` lines (`...----status----reason`)

    Returns `(accounts, skipped_lines)`.
    """
    accounts: list[ParsedAccount] = []
    by_email: dict[str, ParsedAccount] = {}
    skipped = 0

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        work_line, initial_cookies = _extract_embedded_cookie_json(line)
        parts = _split_line_parts(work_line)
        if len(parts) < 2:
            skipped += 1
            continue

        email = _clean_email(parts[0])
        if not EMAIL_RE.match(email):
            skipped += 1
            continue

        mail_url = ""
        password = ""

        for token in parts[1:]:
            if not token:
                continue
            # Stop scanning trailing export columns (`----status----reason`) or tutorial blocks (`【...】`)
            if token.lower() in KNOWN_STATUS_VALUES:
                break
            if token.startswith("【"):
                continue

            if initial_cookies is None:
                maybe_cookies = _try_parse_cookies(token)
                if maybe_cookies is not None:
                    initial_cookies = maybe_cookies
                    continue

            if not mail_url:
                maybe_url = _extract_url(token)
                if maybe_url:
                    mail_url = maybe_url
                    continue

            if not password:
                maybe_pwd = _is_valid_password_candidate(token)
                if maybe_pwd:
                    password = maybe_pwd
                    continue

        if not mail_url and not password:
            skipped += 1
            continue

        key = email.lower()
        if key in by_email:
            existing = by_email[key]
            if not existing.mail_url and mail_url:
                existing.mail_url = mail_url
            if not existing.password and password:
                existing.password = password
            if existing.initial_cookies is None and initial_cookies is not None:
                existing.initial_cookies = initial_cookies
            continue

        acc = ParsedAccount(
            email=email,
            mail_url=mail_url,
            password=password,
            initial_cookies=initial_cookies,
            source_file=source_file,
        )
        by_email[key] = acc
        accounts.append(acc)

    return accounts, skipped
