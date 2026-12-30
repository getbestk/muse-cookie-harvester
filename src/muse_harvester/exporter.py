from __future__ import annotations

import json
from typing import Any

import httpx

from .config import CORE_COOKIE_NAMES
from .models import AccountStatus


def build_core_cookie_header(acc: dict[str, Any]) -> str:
    """Build a compact Cookie header prioritizing muse2api core cookies."""
    raw_json = acc.get("cookies_json") or ""
    if raw_json:
        try:
            cookies = json.loads(raw_json)
            if isinstance(cookies, list):
                by_name: dict[str, str] = {}
                for c in cookies:
                    n = str(c.get("name") or "").strip()
                    v = str(c.get("value") or "").strip()
                    d = str(c.get("domain") or "").strip()
                    if n and v and (n not in by_name or "muse.ai" in d):
                        by_name[n] = v
                parts = [f"{k}={by_name[k]}" for k in CORE_COOKIE_NAMES if k in by_name]
                if parts:
                    return "; ".join(parts)
        except json.JSONDecodeError:
            pass
    if acc.get("cookie_header"):
        return str(acc["cookie_header"])
    if acc.get("hatch_sess"):
        return f"hatch_sess={acc['hatch_sess']}"
    return ""


def build_cookies_dict(acc: dict[str, Any]) -> dict[str, str]:
    raw_json = acc.get("cookies_json") or ""
    by_name: dict[str, str] = {}
    if raw_json:
        try:
            cookies = json.loads(raw_json)
            if isinstance(cookies, list):
                for c in cookies:
                    n = str(c.get("name") or "").strip()
                    v = str(c.get("value") or "").strip()
                    d = str(c.get("domain") or "").strip()
                    if n and v and (n not in by_name or "muse.ai" in d):
                        by_name[n] = v
        except json.JSONDecodeError:
            pass
    if not by_name and acc.get("hatch_sess"):
        by_name["hatch_sess"] = str(acc["hatch_sess"])
    return by_name


def export_muse2api_batch_txt(accounts: list[dict[str, Any]]) -> str:
    """Export in `muse2api` pool batch-import format: `email | hatch_sess=...; ...`."""
    lines: list[str] = []
    for acc in accounts:
        header = build_core_cookie_header(acc)
        if not header or "hatch_sess=" not in header:
            continue
        lines.append(f"{acc['email']} | {header}")
    return "\n".join(lines) + ("\n" if lines else "")


def export_cookie_header_txt(accounts: list[dict[str, Any]]) -> str:
    """Export as `email----cookie_header`."""
    lines: list[str] = []
    for acc in accounts:
        header = acc.get("cookie_header") or build_core_cookie_header(acc)
        if not header:
            continue
        lines.append(f"{acc['email']}----{header}")
    return "\n".join(lines) + ("\n" if lines else "")


def export_full_json(accounts: list[dict[str, Any]]) -> str:
    """Export structured JSON including both `muse2api` dict and full browser cookie array."""
    items: list[dict[str, Any]] = []
    for acc in accounts:
        cookies_list: list[dict[str, Any]] = []
        if acc.get("cookies_json"):
            try:
                cookies_list = json.loads(acc["cookies_json"])
            except json.JSONDecodeError:
                cookies_list = []
        items.append(
            {
                "label": acc["email"],
                "email": acc["email"],
                "status": acc["status"],
                "cookie_valid": acc.get("cookie_valid"),
                "cookies": build_cookies_dict(acc),
                "cookie_header": build_core_cookie_header(acc),
                "raw_cookies": cookies_list,
                "updated_at": acc.get("updated_at", ""),
            }
        )
    return json.dumps({"accounts": items}, ensure_ascii=False, indent=2)


def export_failed_txt(accounts: list[dict[str, Any]]) -> str:
    """Export non-success accounts using dynamic credential columns compatible with re-import.

    - Mail-only: `email----mail_url----status----reason`
    - Password-only: `email----password----status----reason`
    - Hybrid: `email----password----mail_url----status----reason`
    """
    lines: list[str] = []
    for acc in accounts:
        if acc.get("status") == AccountStatus.SUCCESS.value:
            continue
        reason = (acc.get("reason") or "").replace("\r", " ").replace("\n", " ").strip()
        parts: list[str] = [str(acc["email"])]
        pwd = str(acc.get("password") or "").strip()
        mail_url = str(acc.get("mail_url") or "").strip()
        if pwd:
            parts.append(pwd)
        if mail_url:
            parts.append(mail_url)
        parts.append(str(acc["status"]))
        parts.append(reason)
        lines.append("----".join(parts))
    return "\n".join(lines) + ("\n" if lines else "")


async def push_accounts_to_muse2api(
    accounts: list[dict[str, Any]],
    gateway_url: str,
    admin_key: str,
) -> dict[str, Any]:
    """Push harvested accounts to a `muse2api` Admin API (`POST /admin/accounts`)."""
    base = gateway_url.strip().rstrip("/")
    if not base:
        raise ValueError("muse2api 地址不能为空")
    headers = {"Content-Type": "application/json"}
    if admin_key.strip():
        headers["Authorization"] = f"Bearer {admin_key.strip()}"

    succeeded = 0
    failed = 0
    details: list[dict[str, Any]] = []

    async with httpx.AsyncClient(timeout=20.0, trust_env=False) as client:
        for acc in accounts:
            cookies_dict = build_cookies_dict(acc)
            cookie_header = build_core_cookie_header(acc)
            if "hatch_sess" not in cookies_dict:
                failed += 1
                details.append({"email": acc["email"], "ok": False, "error": "缺少 hatch_sess"})
                continue

            payload = {
                "label": acc["email"],
                "cookies": cookies_dict,
                "cookie": cookie_header,
            }
            try:
                resp = await client.post(f"{base}/admin/accounts", headers=headers, json=payload)
                if resp.status_code < 300:
                    succeeded += 1
                    details.append({"email": acc["email"], "ok": True, "status": resp.status_code})
                else:
                    failed += 1
                    details.append(
                        {
                            "email": acc["email"],
                            "ok": False,
                            "status": resp.status_code,
                            "error": resp.text[:200],
                        }
                    )
            except Exception as exc:
                failed += 1
                details.append({"email": acc["email"], "ok": False, "error": str(exc)[:200]})

    return {
        "total": len(accounts),
        "succeeded": succeeded,
        "failed": failed,
        "details": details,
    }
