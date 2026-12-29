from __future__ import annotations

import json
import re
from typing import Any

from .models import ParsedAccount

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
SEP_RE = re.compile(r"-{2,}")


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


def parse_accounts_text(text: str, source_file: str = "") -> tuple[list[ParsedAccount], int]:
    """Parse lines containing `email----mail_url[----cookies_json]`.

    Supports 2+ consecutive dashes as separator, ignores blank lines and
    comment/tutorial lines, and deduplicates by lowercased email.
    Returns `(accounts, skipped_lines)`.
    """
    accounts: list[ParsedAccount] = []
    seen: set[str] = set()
    skipped = 0

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        # Split only on `--` or more, preserving JSON cookie payloads cleanly.
        # Note: JSON cookies can contain `--` inside tokens/values, so split max 2 times first.
        parts = SEP_RE.split(line, maxsplit=2)
        if len(parts) < 2:
            skipped += 1
            continue

        email = parts[0].strip()
        if not EMAIL_RE.match(email):
            skipped += 1
            continue

        rest = parts[1:]
        mail_url = ""
        initial_cookies: list[dict[str, Any]] | None = None

        if URL_RE.match(rest[0].strip()):
            mail_url = rest[0].strip()
            if len(rest) > 1:
                initial_cookies = _try_parse_cookies(rest[1])
        elif len(rest) > 1:
            # Handle optional middle column like `email----password----http://...`
            sub_parts = SEP_RE.split(rest[1], maxsplit=1)
            if URL_RE.match(sub_parts[0].strip()):
                mail_url = sub_parts[0].strip()
                if len(sub_parts) > 1:
                    initial_cookies = _try_parse_cookies(sub_parts[1])

        if not mail_url:
            skipped += 1
            continue

        key = email.lower()
        if key in seen:
            continue
        seen.add(key)

        accounts.append(
            ParsedAccount(
                email=email,
                mail_url=mail_url,
                initial_cookies=initial_cookies,
                source_file=source_file,
                raw_line=line[:500],
            )
        )

    return accounts, skipped
