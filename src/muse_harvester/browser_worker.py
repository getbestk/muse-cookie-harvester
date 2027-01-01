from __future__ import annotations

import asyncio
import json
import random
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from patchright.async_api import Browser, BrowserContext, Page, async_playwright

from .config import DEFAULT_MUSE_URL, SCREENSHOTS_DIR, ensure_dirs
from .mail_client import MailClient, MailSnapshot
from .models import AccountStatus
from .proxy_manager import ProxyLease

VIEWPORTS = (
    {"width": 1280, "height": 800},
    {"width": 1366, "height": 768},
    {"width": 1440, "height": 900},
    {"width": 1360, "height": 820},
)

VERIFY_TEXT_HINTS = (
    "confirm you're human",
    "confirm you are human",
    "confirm it's you",
    "security check",
    "verify your identity",
    "enter the characters",
    "solve this puzzle",
    "complete the captcha",
    "not a robot",
    "suspicious activity",
    "unusual activity",
    "too many attempts",
    "too many requests",
    "try again later",
    "temporarily blocked",
    "temporarily locked",
    "we need to verify",
    "action needed",
    "human verification",
    "人間であることを確認",
    "确认你是真人",
    "确认您是真人",
    "確認你是真人",
)

ADD_CARD_HINTS = (
    "add card",
    "add a card",
    "add payment method",
    "credit or debit card",
    "enter your card",
    "verify your card",
)

WRONG_PASSWORD_HINTS = (
    "incorrect password",
    "wrong password",
    "password is incorrect",
    "password you entered is incorrect",
    "password you've entered is incorrect",
    "password you’ve entered is incorrect",
    "invalid password",
    "password doesn't match",
    "password does not match",
    "the password that you've entered is incorrect",
    "check your password",
    "密码错误",
    "密码不正确",
)

NON_EMAIL_2FA_HINTS = (
    "authenticator app",
    "authentication app",
    "login approvals",
    "enter the code from your phone",
    "text message (sms)",
    "sent a code to your phone",
    "code on whatsapp",
    "sent a code to your whatsapp",
    "via whatsapp",
    "whatsapp message",
    "check your whatsapp",
    "send code via whatsapp",
    "use a recovery code",
)

TWO_FA_TEXT_HINTS = (
    "two-factor authentication",
    *NON_EMAIL_2FA_HINTS,
)

OTP_INVALID_HINTS = (
    "code is incorrect",
    "incorrect or has expired",
    "code has expired",
    "invalid code",
    "code doesn't match",
    "code does not match",
    "wrong code",
    "enter a valid code",
    "验证码错误",
    "验证码已过期",
    "验证码无效",
)

BANNED_OR_INVALID_HINTS = (
    "account has been disabled",
    "account is disabled",
    "account has been suspended",
    "account is suspended",
    "your account was disabled",
    "couldn't find your account",
    "couldn’t find your account",
    "no account found",
    "doesn't match any account",
    "invalid email",
    "valid email",
    "not eligible",
    "join the waitlist",
    "waitlist",
    "not available in your country",
    "not available in your region",
    "region is not supported",
    "unlinked",
    "解除关联",
    "账号已停用",
    "账号被封",
)

PROXY_ERROR_HINTS = (
    "err_proxy",
    "err_tunnel",
    "err_timed_out",
    "err_connection_reset",
    "err_connection_refused",
    "err_connection_closed",
    "err_name_not_resolved",
    "err_empty_response",
    "err_ssl",
    "ns_error_proxy",
    "net::err_",
    "timeout",
)

PASSWORD_SWITCH_SELECTORS = (
    'button:has-text("Enter password instead")',
    'a:has-text("Enter password instead")',
    '[role="button"]:has-text("Enter password instead")',
    'button:has-text("Use password")',
    'a:has-text("Use password")',
    'button:has-text("Log in with password")',
    'a:has-text("Log in with password")',
    'button:has-text("Sign in with password")',
    'a:has-text("Sign in with password")',
    'button:has-text("Continue with password")',
    'button:has-text("改用密码")',
    'button:has-text("密码登录")',
)

OTP_SWITCH_SELECTORS = (
    'button:has-text("Use a code instead")',
    'a:has-text("Use a code instead")',
    'button:has-text("Use code instead")',
    'a:has-text("Use code instead")',
    'button:has-text("Enter code instead")',
    'a:has-text("Enter code instead")',
    'button:has-text("Log in with a code")',
    'a:has-text("Log in with a code")',
    'button:has-text("Log in with code")',
    'a:has-text("Log in with code")',
    'button:has-text("Email code")',
    'button:has-text("Email a code")',
    'button:has-text("Send code")',
    'button:has-text("Send a code")',
    'button:has-text("Get a code")',
    'button:has-text("Use a code")',
    'button:has-text("Try another way")',
    'a:has-text("Try another way")',
)

TWO_FA_TRY_ANOTHER_SELECTORS = (
    'button:has-text("Try another way")',
    'a:has-text("Try another way")',
    '[role="button"]:has-text("Try another way")',
    'button:has-text("Choose another way")',
    'a:has-text("Choose another way")',
    'button:has-text("More ways")',
    'button:has-text("Other ways")',
    'button:has-text("Use another method")',
    'button:has-text("尝试其他方式")',
)

TWO_FA_EMAIL_OPTION_SELECTORS = (
    'button:has-text("Send code to email")',
    'button:has-text("Email code")',
    'button:has-text("Use email")',
    'a:has-text("Use email")',
    'label:has-text("Email")',
    '[role="radio"]:has-text("Email")',
    '[role="option"]:has-text("Email")',
    'button:has-text("Email")',
    '[role="button"]:has-text("Email")',
    'label:has-text("@")',
    '[role="radio"]:has-text("@")',
    '[role="button"]:has-text("@")',
    'button:has-text("邮箱")',
    'label:has-text("邮箱")',
)

RESEND_CODE_SELECTORS = (
    'button:has-text("Resend code")',
    'a:has-text("Resend code")',
    '[role="button"]:has-text("Resend code")',
    'button:has-text("Send new code")',
    'a:has-text("Send new code")',
    'button:has-text("Get a new code")',
    'a:has-text("Get a new code")',
    'button:has-text("Resend")',
    'a:has-text("Resend")',
    'button:has-text("重新发送")',
    'a:has-text("重新发送")',
)

LogCallback = Callable[[str, str], Awaitable[None]]


@dataclass
class LoginResult:
    status: AccountStatus
    reason: str = ""
    cookies: list[dict[str, Any]] | None = None
    screenshot_path: str = ""
    cookie_valid: int | None = None
    is_risk_event: bool = False  # True if proxy/global risk counter should increment


async def _noop_log(level: str, msg: str) -> None:
    return None


def choose_auth_action(
    state: str,
    has_password: bool,
    has_mail_url: bool,
    hybrid_preference: str = "password_first",
) -> str:
    """Decide how to proceed on `otp_prompt` or `password_prompt` given available credentials and preference.

    Returns one of: `use_password`, `switch_to_password`, `use_otp`, `switch_to_otp`, `unsupported`.
    """
    pref = "mail_first" if hybrid_preference == "mail_first" else "password_first"

    if state == "password_prompt":
        if has_password and (not has_mail_url or pref == "password_first"):
            return "use_password"
        if has_mail_url:
            return "switch_to_otp"
        return "unsupported"

    if state == "otp_prompt":
        if has_password and (not has_mail_url or pref == "password_first"):
            return "switch_to_password"
        if has_mail_url:
            return "use_otp"
        return "unsupported"

    return "unsupported"


async def _save_screenshot(page: Page, account_id: int, tag: str) -> str:
    ensure_dirs()
    ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    fname = f"acc_{account_id}_{tag}_{ts}.png"
    out = SCREENSHOTS_DIR / fname
    try:
        await page.screenshot(path=str(out), full_page=False, timeout=8000)
        return fname
    except Exception:
        return ""


async def _launch_browser(p: Any, channel: str, headless: bool, proxy_url: str) -> Browser:
    launch_args = [
        "--disable-blink-features=AutomationControlled",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    channels_to_try = [channel] if channel in ("chrome", "msedge") else []
    for fallback in ("chrome", "msedge", ""):
        if fallback not in channels_to_try:
            channels_to_try.append(fallback)

    last_err: Exception | None = None
    for ch in channels_to_try:
        try:
            kwargs: dict[str, Any] = {
                "headless": headless,
                "proxy": {"server": proxy_url},
                "args": launch_args,
            }
            if ch:
                kwargs["channel"] = ch
            return await p.chromium.launch(**kwargs)
        except Exception as exc:
            last_err = exc
            continue
    assert last_err is not None
    raise last_err


async def _extract_muse_cookies(ctx: BrowserContext) -> list[dict[str, Any]]:
    cookies = await ctx.cookies(["https://muse.ai", "https://www.muse.ai"])
    cleaned: list[dict[str, Any]] = []
    for c in cookies:
        if not c.get("name") or not c.get("value"):
            continue
        cleaned.append(
            {
                "name": c["name"],
                "value": c["value"],
                "domain": c.get("domain", ""),
                "path": c.get("path", "/"),
                "httpOnly": bool(c.get("httpOnly", False)),
                "secure": bool(c.get("secure", False)),
                "sameSite": c.get("sameSite", "Lax"),
                "expires": c.get("expires", -1),
            }
        )
    return cleaned


def _has_hatch_sess(cookies: list[dict[str, Any]]) -> bool:
    return any(c.get("name") == "hatch_sess" and c.get("value") for c in cookies)


async def _click_first_visible(page: Page, selectors: tuple[str, ...]) -> bool:
    for sel in selectors:
        loc = page.locator(sel)
        try:
            cnt = await loc.count()
            for i in range(cnt):
                el = loc.nth(i)
                if await el.is_visible():
                    await el.click(timeout=4000)
                    return True
        except Exception:
            continue
    return False


def classify_page_snapshot(
    url: str,
    title: str,
    text: str,
    alerts: str,
    iframes: list[str],
    has_otp: bool,
    has_email: bool,
    has_pwd: bool,
) -> tuple[str, str]:
    """Classify a rendered page snapshot into a login state.

    Returns `(state_kind, detail)` where `state_kind` is one of:
    `logged_in`, `wrong_password`, `otp_prompt`, `password_prompt`,
    `verify`, `2fa`, `banned`, `landing`, `unknown`.
    """
    low_url = (url or "").lower()
    low = (text or "").lower()
    low_alerts = (alerts or "").lower()
    combined_low = f"{low_alerts}\n{low}"

    # Check if already on chat workspace
    if "muse.ai" in low_url and (
        "chat" in (title or "").lower()
        or ("chats" in low and "muse" in low and not has_email and not has_pwd)
    ):
        return "logged_in", f"title={title}"

    # Check wrong password first (stays on password screen with inline error)
    for hint in WRONG_PASSWORD_HINTS:
        if hint in combined_low:
            return "wrong_password", f"密码错误: {alerts or hint}"

    # Check captcha / checkpoint iframes or URLs
    if any(k in low_url for k in ("checkpoint", "challenge", "captcha", "verify", "blocked")):
        return "verify", f"风控/验证跳转: {url}"
    if any(any(k in src for k in ("captcha", "arkose", "turnstile", "funcaptcha", "challenge")) for src in iframes):
        return "verify", "检测到人机验证组件 (CAPTCHA/Challenge)"

    for hint in ADD_CARD_HINTS:
        if hint in low:
            return "verify", f"页面弹出绑卡提示 ({hint})，已按策略跳过"

    for hint in VERIFY_TEXT_HINTS:
        if hint in low:
            return "verify", f"页面触发验证提示: {hint}"

    for hint in BANNED_OR_INVALID_HINTS:
        if hint in low:
            return "banned", f"账号失效或受限: {hint}"

    # Guard: muse.ai marketing landing page mentions apps like WhatsApp below the fold.
    # Never classify the email-entry landing page as External 2FA.
    if has_email and not has_pwd and not has_otp:
        return "landing", "位于邮箱输入页"

    if has_pwd:
        return "password_prompt", "页面要求输入密码"

    # External 2FA methods that explicitly require non-email channels (caller may still try switching to email)
    for hint in NON_EMAIL_2FA_HINTS:
        if hint in low:
            return "2fa", f"需要额外两步验证: {hint}"

    # Email Challenge (including 2FA screens whose code is sent to email)
    if (
        has_otp
        or "enter your code" in low
        or "enter the code" in low
        or "code we sent" in low
        or "6-digit" in low
        or "8-digit" in low
    ):
        return "otp_prompt", "等待邮箱验证码"

    if "two-factor authentication" in low:
        return "2fa", "需要额外两步验证: two-factor authentication"

    snippet = re.sub(r"\s+", " ", text or "")[:160]
    return "unknown", f"url={url} | {snippet}"


async def _detect_page_state(page: Page) -> tuple[str, str]:
    """Inspect current URL, title, visible text, and iframes."""
    url = page.url or ""
    try:
        title = (await page.title() or "").strip()
    except Exception:
        title = ""

    try:
        info = await page.evaluate(
            """() => {
                const isVis = (el) => {
                    if (!el) return false;
                    const s = getComputedStyle(el);
                    if (s.display === 'none' || s.visibility === 'hidden' || s.opacity === '0') return false;
                    const r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0;
                };
                const anyVis = (sel) => Array.from(document.querySelectorAll(sel)).some(isVis);
                const text = (document.body ? document.body.innerText : '').slice(0, 3500);
                const alerts = Array.from(document.querySelectorAll('[role="alert"], .error, [data-error]'))
                    .filter(isVis)
                    .map(a => (a.innerText || '').trim())
                    .filter(Boolean)
                    .join(' | ');
                const iframes = Array.from(document.querySelectorAll('iframe')).map(f => (f.src || f.title || '').toLowerCase());
                const hasOtp = anyVis('input[autocomplete="one-time-code"], input[aria-label*="security code" i], input[aria-label*="6-digit" i], input[aria-label*="8-digit" i], input[aria-label*="verification code" i], input[inputmode="numeric"]');
                const hasEmail = anyVis('input[type="email"], input[placeholder*="email" i], input[aria-label*="email" i]');
                const hasPwd = anyVis('input[type="password"]');
                return { text, alerts, iframes, hasOtp, hasEmail, hasPwd };
            }"""
        )
    except Exception:
        return "unknown", f"url={url}"

    return classify_page_snapshot(
        url=url,
        title=title,
        text=info.get("text") or "",
        alerts=info.get("alerts") or "",
        iframes=info.get("iframes") or [],
        has_otp=bool(info.get("hasOtp")),
        has_email=bool(info.get("hasEmail")),
        has_pwd=bool(info.get("hasPwd")),
    )


async def _detect_otp_invalid_error(page: Page) -> str | None:
    """Return error text if the OTP page reports an invalid or expired code."""
    try:
        info = await page.evaluate(
            """() => {
                const isVis = (el) => {
                    if (!el) return false;
                    const s = getComputedStyle(el);
                    if (s.display === 'none' || s.visibility === 'hidden' || s.opacity === '0') return false;
                    const r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0;
                };
                const alerts = Array.from(document.querySelectorAll('[role="alert"], .error, [data-error]'))
                    .filter(isVis)
                    .map(a => (a.innerText || '').trim())
                    .filter(Boolean)
                    .join(' | ');
                const text = (document.body ? document.body.innerText : '').slice(0, 2000);
                return { alerts, text };
            }"""
        )
    except Exception:
        return None
    alerts = str(info.get("alerts") or "")
    combined = f"{alerts}\n{info.get('text') or ''}".lower()
    for hint in OTP_INVALID_HINTS:
        if hint in combined:
            return alerts or hint
    return None


def evaluate_session_payload(data: Any) -> tuple[bool, str, str]:
    """Evaluate `GET https://muse.ai/api/session` JSON payload.

    Returns `(is_valid, reason_message, kind)` where `kind` is one of:
    `valid`, `checkpoint_required`, `vm_disabled`, `unavailable`.
    """
    if not isinstance(data, dict):
        return True, "有效 (HTTP 200)", "valid"

    status_str = str(data.get("status") or "").strip().lower()
    vm_id = str(data.get("vm_id") or "").strip()
    vm_state = str(data.get("vm_state") or "").strip().upper()
    endpoint_url = str(data.get("endpoint_url") or "").strip()
    issue = data.get("vm_resolution_issue")
    lookup_failure = str(issue.get("lookupFailure") or "").strip() if isinstance(issue, dict) else ""

    if lookup_failure and "checkpoint" in lookup_failure.lower():
        return (
            False,
            f"需过 Meta 检查点 (status={status_str or 'unavailable'}, lookupFailure={lookup_failure})",
            "checkpoint_required",
        )

    if vm_state == "DISABLED":
        suffix = f", vm={vm_id[:8]}" if vm_id else ""
        return (
            False,
            f"云端工作区已禁用 (vm_state=DISABLED{suffix})",
            "vm_disabled",
        )

    if status_str == "unavailable" or (status_str and status_str not in ("assigned", "ok", "ready") and not vm_id and not endpoint_url):
        extra = f", lookupFailure={lookup_failure}" if lookup_failure else ""
        return (
            False,
            f"工作区不可用 (status={status_str}{extra})",
            "unavailable",
        )

    label = status_str or "ok"
    return True, f"有效 (status={label}{', vm=' + vm_id[:8] if vm_id else ''})", "valid"


async def validate_cookies_http(
    cookies_json: str,
    cookie_header: str,
    proxy_url: str,
) -> tuple[bool, str]:
    """Validate stored Muse cookies via `GET https://muse.ai/api/session`."""
    ok, msg, _kind = await _validate_cookies_http_detailed(cookies_json, cookie_header, proxy_url)
    return ok, msg


async def _validate_cookies_http_detailed(
    cookies_json: str,
    cookie_header: str,
    proxy_url: str,
) -> tuple[bool, str, str]:
    """Validate stored Muse cookies via `GET https://muse.ai/api/session`, returning `(ok, msg, kind)`."""
    header = cookie_header.strip()
    if not header and cookies_json:
        try:
            items = json.loads(cookies_json)
            by_name = {c["name"]: c["value"] for c in items if c.get("name") and c.get("value")}
            header = "; ".join(f"{k}={v}" for k, v in by_name.items())
        except Exception:
            pass
    if not header or "hatch_sess=" not in header:
        return False, "缺少 hatch_sess", "missing_sess"

    try:
        async with httpx.AsyncClient(
            proxy=proxy_url,
            timeout=18.0,
            follow_redirects=True,
            trust_env=False,
        ) as client:
            resp = await client.get(
                "https://muse.ai/api/session",
                headers={
                    "Cookie": header,
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                    ),
                    "Accept": "application/json",
                },
            )
            if resp.status_code == 200:
                try:
                    data = resp.json()
                except Exception:
                    return True, "有效 (HTTP 200)", "valid"
                return evaluate_session_payload(data)
            if resp.status_code in (401, 403):
                return False, f"已失效 (HTTP {resp.status_code})", "http_auth_error"
            return False, f"校验异常 (HTTP {resp.status_code})", "http_error"
    except Exception as exc:
        return False, f"校验网络错误: {str(exc)[:100]}", "network_error"


async def _settle_and_validate_cookies(
    page: Page,
    ctx: BrowserContext,
    account_id: int,
    lease: ProxyLease,
    initial_cookies: list[dict[str, Any]],
) -> LoginResult:
    """Wait for post-login redirects (`bootstrap` / `cvm_gate` / `auth.meta.com`) to finish, then validate `/api/session`."""
    cookies = initial_cookies
    for tick in range(12):
        names = {c.get("name") for c in cookies}
        url_low = (page.url or "").lower()
        try:
            title_low = (await page.title() or "").lower()
        except Exception:
            title_low = ""
        try:
            body_head = (
                await page.evaluate("() => (document.body ? document.body.innerText : '').slice(0, 160).toLowerCase()")
            ) or ""
        except Exception:
            body_head = ""

        # Stop immediately if Meta redirected to a checkpoint / auth gate or wiped hatch_sess
        if not _has_hatch_sess(cookies):
            break
        if any(k in url_low for k in ("checkpoint", "challenge", "captcha", "blocked")):
            break

        is_redirecting = (
            "redirecting" in body_head
            or "logging in" in body_head
            or "loading " in title_low
            or "auth.meta.com" in url_low
            or "cvm_gate" in url_low
        )
        has_checkpoint_cookie = any("checkpoint" in str(n or "").lower() for n in names)
        has_one_tap = "__Host-hatch_one_tap" in names

        # Only finish settling early if we have one_tap + core cookies and are no longer redirecting
        if not is_redirecting and not has_checkpoint_cookie and has_one_tap:
            if ("hatch_vml" in names and "hatch_gw" in names) or tick >= 4:
                break

        await page.wait_for_timeout(1000)
        cookies = await _extract_muse_cookies(ctx)

    cur_state, cur_detail = await _detect_page_state(page)
    cookie_names = [str(c.get("name") or "") for c in cookies]
    has_checkpoint_cookie = any("checkpoint" in n.lower() for n in cookie_names)

    if not _has_hatch_sess(cookies) or cur_state == "verify":
        shot = await _save_screenshot(page, account_id, "post_login_checkpoint")
        if cur_state == "verify" or has_checkpoint_cookie:
            return LoginResult(
                status=AccountStatus.NEED_VERIFY,
                reason=f"登录后触发 Meta Checkpoint 验证 ({cur_detail})",
                screenshot_path=shot,
                is_risk_event=True,
            )
        if cur_state == "2fa":
            return LoginResult(
                status=AccountStatus.NEED_2FA,
                reason=cur_detail,
                screenshot_path=shot,
                is_risk_event=False,
            )
        if cur_state == "banned":
            return LoginResult(
                status=AccountStatus.INVALID_OR_BANNED,
                reason=cur_detail,
                screenshot_path=shot,
                is_risk_event=False,
            )
        return LoginResult(
            status=AccountStatus.UNKNOWN_ERROR,
            reason=f"登录后 hatch_sess 被清除 ({cur_detail})",
            screenshot_path=shot,
            is_risk_event=False,
        )

    by_name = {c["name"]: c["value"] for c in cookies}
    hdr = "; ".join(f"{k}={v}" for k, v in by_name.items())
    ok, val_msg, val_kind = await _validate_cookies_http_detailed("", hdr, lease.proxy_url)

    if val_kind == "checkpoint_required" or (not ok and has_checkpoint_cookie):
        shot = await _save_screenshot(page, account_id, "post_login_checkpoint")
        return LoginResult(
            status=AccountStatus.NEED_VERIFY,
            reason=f"登录后被 Muse 检查点拦截: {val_msg}",
            screenshot_path=shot,
            is_risk_event=True,
        )
    if val_kind == "vm_disabled":
        shot = await _save_screenshot(page, account_id, "vm_disabled")
        return LoginResult(
            status=AccountStatus.INVALID_OR_BANNED,
            reason=f"账号云端工作区已被官方停用: {val_msg}",
            screenshot_path=shot,
            is_risk_event=False,
        )
    if val_kind == "unavailable":
        shot = await _save_screenshot(page, account_id, "session_unavailable")
        return LoginResult(
            status=AccountStatus.NEED_VERIFY,
            reason=f"登录后工作区不可用: {val_msg}",
            screenshot_path=shot,
            is_risk_event=True,
        )

    core_found = [
        k
        for k in ("hatch_sess", "hatch_vml", "hatch_gw", "hatch_native_auth_device", "__Host-hatch_one_tap")
        if k in by_name
    ]
    reason = f"提取成功 ({', '.join(core_found)}) | 复检: {val_msg}"
    return LoginResult(
        status=AccountStatus.SUCCESS,
        reason=reason,
        cookies=cookies,
        cookie_valid=1 if ok else 0,
        is_risk_event=False,
    )


async def _try_switch_to_password(page: Page, log: LogCallback) -> tuple[bool, str, str]:
    clicked = await _click_first_visible(page, PASSWORD_SWITCH_SELECTORS)
    if not clicked:
        return False, "otp_prompt", "未找到切换密码登录按钮"
    await log("info", "已点击切换密码登录，等待密码输入框...")
    for _ in range(8):
        await page.wait_for_timeout(1000)
        st, dt = await _detect_page_state(page)
        if st == "password_prompt":
            return True, st, dt
        if st in ("verify", "banned", "2fa", "logged_in"):
            return False, st, dt
    st, dt = await _detect_page_state(page)
    return st == "password_prompt", st, dt


async def _try_switch_to_otp(page: Page, log: LogCallback) -> tuple[bool, str, str]:
    clicked = await _click_first_visible(page, OTP_SWITCH_SELECTORS)
    if not clicked:
        return False, "password_prompt", "未找到切换邮箱验证码按钮"
    await log("info", "已点击切换邮箱验证码登录，等待验证码页面...")
    for _ in range(8):
        await page.wait_for_timeout(1000)
        st, dt = await _detect_page_state(page)
        if st == "otp_prompt":
            return True, st, dt
        if st in ("verify", "banned", "2fa", "logged_in"):
            return False, st, dt
    st, dt = await _detect_page_state(page)
    return st == "otp_prompt", st, dt


async def _try_switch_2fa_to_email(
    page: Page,
    mail_url: str,
    mail_client: MailClient,
    baseline: MailSnapshot | None,
    log: LogCallback,
    *,
    email: str = "",
    proxy_url: str | None = None,
    browser_channel: str = "chrome",
) -> tuple[bool, str, str, MailSnapshot | None]:
    """Attempt to switch a 2FA screen (directly or via `Try another way`) to email verification."""
    # Refresh mailbox baseline before triggering email code delivery
    fresh_baseline = baseline
    try:
        fresh_baseline = await mail_client.fetch_snapshot(
            mail_url,
            email=email,
            proxy_url=proxy_url,
            allow_browser=True,
            browser_channel=browser_channel,
        )
    except Exception:
        pass

    picked_email = await _click_first_visible(page, TWO_FA_EMAIL_OPTION_SELECTORS)
    if not picked_email:
        opened_menu = await _click_first_visible(page, TWO_FA_TRY_ANOTHER_SELECTORS)
        if not opened_menu:
            return False, "2fa", "两步验证页面未提供切换邮箱验证入口", fresh_baseline
        await log("info", "两步验证页已点击 Try another way，查找邮箱验证选项...")
        for _ in range(4):
            await page.wait_for_timeout(1000)
            picked_email = await _click_first_visible(page, TWO_FA_EMAIL_OPTION_SELECTORS)
            if picked_email:
                break

    if not picked_email:
        return False, "2fa", "两步验证仅支持外部方式（未提供邮箱验证码选项）", fresh_baseline

    await log("info", "已选择邮箱验证方式，等待发送验证码...")
    await page.wait_for_timeout(700)
    await _click_first_visible(
        page,
        (
            'button[type="submit"]:has-text("Continue")',
            'button:has-text("Continue")',
            'button[type="submit"]:has-text("Next")',
            'button:has-text("Next")',
            'button:has-text("Send code")',
            'button:has-text("Send")',
        ),
    )

    for _ in range(8):
        await page.wait_for_timeout(1000)
        st, dt = await _detect_page_state(page)
        if st == "otp_prompt":
            return True, st, dt, fresh_baseline
        if st in ("verify", "banned", "logged_in"):
            return False, st, dt, fresh_baseline

    st, dt = await _detect_page_state(page)
    return st == "otp_prompt", st, dt, fresh_baseline


async def _fill_and_submit_otp(page: Page, code: str) -> None:
    otp_loc = page.locator(
        'input[autocomplete="one-time-code"], '
        'input[aria-label*="security code" i], '
        'input[aria-label*="6-digit" i], '
        'input[aria-label*="8-digit" i], '
        'input[aria-label*="verification code" i], '
        'input[inputmode="numeric"]'
    )
    cnt = await otp_loc.count()
    if cnt == 1:
        await otp_loc.first.click()
        await page.wait_for_timeout(random.randint(200, 450))
        await otp_loc.first.fill("")
        await otp_loc.first.type(code, delay=random.randint(60, 115))
    elif cnt >= len(code):
        # Clear all OTP boxes first in case this is a retry after an expired code
        for idx in range(min(cnt, 8)):
            try:
                await otp_loc.nth(idx).fill("")
            except Exception:
                pass
        for idx, ch in enumerate(code):
            await otp_loc.nth(idx).fill(ch)
            await page.wait_for_timeout(random.randint(50, 110))
    else:
        fallback_in = page.locator('input:not([type="hidden"]):not([type="checkbox"])').first
        await fallback_in.click()
        await fallback_in.fill("")
        await fallback_in.type(code, delay=random.randint(60, 115))

    await page.wait_for_timeout(1800)
    submit_btn = page.locator(
        'button[data-pel-click="login_otp_confirm_click"], '
        'button[type="submit"]:has-text("Next"), '
        'button[type="submit"]:has-text("Continue"), '
        'button[type="submit"]:has-text("Verify"), '
        'button:has-text("Next"), '
        'button:has-text("Continue")'
    )
    if await submit_btn.count() > 0:
        try:
            if await submit_btn.first.is_visible() and await submit_btn.first.is_enabled():
                await submit_btn.first.click(timeout=3000)
        except Exception:
            pass


async def _complete_otp_login(
    page: Page,
    ctx: BrowserContext,
    account_id: int,
    mail_url: str,
    baseline: MailSnapshot | None,
    lease: ProxyLease,
    mail_client: MailClient,
    mail_timeout: int,
    mail_interval: int,
    cancel_event: asyncio.Event | None,
    log: LogCallback,
    *,
    email: str = "",
    browser_channel: str = "chrome",
) -> LoginResult:
    cur_baseline = baseline
    rejected_codes: set[str] = set()

    for otp_attempt in range(2):
        await log("info", f"已进入验证码页，轮询接码中 (超时 {mail_timeout}s)...")
        code, snap = await mail_client.wait_for_new_code(
            mail_url=mail_url,
            baseline=cur_baseline,
            timeout_sec=mail_timeout,
            interval_sec=mail_interval,
            cancel_event=cancel_event,
            exclude_codes=rejected_codes or None,
            email=email,
            proxy_url=lease.proxy_url,
            allow_browser=True,
            browser_channel=browser_channel,
        )
        if cancel_event and cancel_event.is_set():
            return LoginResult(status=AccountStatus.PENDING, reason="任务已停止")

        if snap and snap.is_gated:
            shot = await _save_screenshot(page, account_id, "mailbox_gate")
            return LoginResult(
                status=AccountStatus.NEED_VERIFY,
                reason=f"接码页触发人机验证或鉴权墙（未绕过）: {snap.gate_reason}",
                screenshot_path=shot,
                is_risk_event=False,
            )

        if snap and snap.is_invalid_mailbox:
            shot = await _save_screenshot(page, account_id, "invalid_mailbox")
            return LoginResult(
                status=AccountStatus.INVALID_OR_BANNED,
                reason=f"接码邮箱不可用: {snap.invalid_reason}",
                screenshot_path=shot,
                is_risk_event=False,
            )

        if not code:
            shot = await _save_screenshot(page, account_id, "mail_timeout")
            extra = f" (最新邮件: {snap.subject})" if (snap and snap.subject) else ""
            return LoginResult(
                status=AccountStatus.MAIL_TIMEOUT,
                reason=f"等待 {mail_timeout}s 未收到新验证码{extra}",
                screenshot_path=shot,
                is_risk_event=False,
            )

        via_tag = f" [{snap.resolved_via}]" if (snap and snap.resolved_via) else ""
        await log("info", f"收到验证码 {code}{via_tag}，正在填入登录...")
        await _fill_and_submit_otp(page, code)

        should_retry = False
        for _ in range(25):
            await page.wait_for_timeout(1000)
            if cancel_event and cancel_event.is_set():
                return LoginResult(status=AccountStatus.PENDING, reason="任务已停止")

            cookies = await _extract_muse_cookies(ctx)
            if _has_hatch_sess(cookies):
                return await _settle_and_validate_cookies(page, ctx, account_id, lease, cookies)

            invalid_err = await _detect_otp_invalid_error(page)
            if invalid_err:
                rejected_codes.add(code)
                if otp_attempt == 0:
                    cur_baseline = snap or cur_baseline
                    try:
                        cur_baseline = await mail_client.fetch_snapshot(
                            mail_url,
                            email=email,
                            proxy_url=lease.proxy_url,
                            allow_browser=True,
                            browser_channel=browser_channel,
                        )
                    except Exception:
                        pass
                    resent = await _click_first_visible(page, RESEND_CODE_SELECTORS)
                    if resent:
                        await log("warn", "验证码提示错误或已过期，已点击 Resend code 刷新基线重新接码 (第 1 次重试)...")
                        await page.wait_for_timeout(1500)
                        should_retry = True
                        break
                    shot = await _save_screenshot(page, account_id, "otp_invalid")
                    return LoginResult(
                        status=AccountStatus.MAIL_TIMEOUT,
                        reason=f"验证码无效或已过期 ({invalid_err})，未找到重发按钮",
                        screenshot_path=shot,
                        is_risk_event=False,
                    )
                shot = await _save_screenshot(page, account_id, "otp_invalid_retry")
                return LoginResult(
                    status=AccountStatus.MAIL_TIMEOUT,
                    reason=f"重发验证码后仍提示无效或已过期 ({invalid_err})",
                    screenshot_path=shot,
                    is_risk_event=False,
                )

            cur_state, cur_detail = await _detect_page_state(page)
            if cur_state == "verify":
                shot = await _save_screenshot(page, account_id, "post_otp_verify")
                return LoginResult(AccountStatus.NEED_VERIFY, cur_detail, screenshot_path=shot, is_risk_event=True)
            if cur_state == "2fa":
                shot = await _save_screenshot(page, account_id, "post_otp_2fa")
                return LoginResult(AccountStatus.NEED_2FA, cur_detail, screenshot_path=shot, is_risk_event=False)
            if cur_state == "banned":
                shot = await _save_screenshot(page, account_id, "post_otp_banned")
                return LoginResult(AccountStatus.INVALID_OR_BANNED, cur_detail, screenshot_path=shot, is_risk_event=False)

        if should_retry:
            continue

        cur_state, cur_detail = await _detect_page_state(page)
        shot = await _save_screenshot(page, account_id, "no_cookie")
        if cur_state == "verify":
            return LoginResult(AccountStatus.NEED_VERIFY, cur_detail, screenshot_path=shot, is_risk_event=True)
        if cur_state == "banned":
            return LoginResult(AccountStatus.INVALID_OR_BANNED, cur_detail, screenshot_path=shot, is_risk_event=False)
        return LoginResult(
            AccountStatus.UNKNOWN_ERROR,
            f"提交验证码后未提取到 hatch_sess ({cur_detail})",
            screenshot_path=shot,
        )

    shot = await _save_screenshot(page, account_id, "otp_exhausted")
    return LoginResult(AccountStatus.MAIL_TIMEOUT, "验证码重试后仍未通过", screenshot_path=shot, is_risk_event=False)


async def _complete_password_login(
    page: Page,
    ctx: BrowserContext,
    account_id: int,
    password: str,
    mail_url: str,
    baseline: MailSnapshot | None,
    lease: ProxyLease,
    mail_client: MailClient,
    mail_timeout: int,
    mail_interval: int,
    cancel_event: asyncio.Event | None,
    log: LogCallback,
    *,
    email: str = "",
    browser_channel: str = "chrome",
) -> LoginResult:
    await log("info", "已进入密码输入页，正在填入密码登录...")
    pwd_loc = page.locator('input[type="password"]:visible')
    if await pwd_loc.count() == 0:
        pwd_loc = page.locator('input[type="password"]')
    if await pwd_loc.count() == 0:
        shot = await _save_screenshot(page, account_id, "no_pwd_input")
        return LoginResult(AccountStatus.UNKNOWN_ERROR, "未找到密码输入框", screenshot_path=shot)

    await pwd_loc.first.click()
    await page.wait_for_timeout(random.randint(200, 450))
    await pwd_loc.first.fill("")
    # Never log plaintext password!
    await pwd_loc.first.type(password, delay=random.randint(45, 95))
    await page.wait_for_timeout(random.randint(350, 800))

    clicked_submit = await _click_first_visible(
        page,
        (
            'button[type="submit"]:has-text("Log in")',
            'button[type="submit"]:has-text("Continue")',
            'button[type="submit"]:has-text("Sign in")',
            'button[type="submit"]:has-text("Next")',
            'button[type="submit"]',
            'button:has-text("Log in")',
            'button:has-text("Continue")',
            'button:has-text("Sign in")',
            'button:has-text("Next")',
        ),
    )
    if not clicked_submit:
        await pwd_loc.first.press("Enter")

    await log("info", "已提交密码，等待登录响应...")

    for tick in range(25):
        await page.wait_for_timeout(1000)
        if cancel_event and cancel_event.is_set():
            return LoginResult(status=AccountStatus.PENDING, reason="任务已停止")

        cookies = await _extract_muse_cookies(ctx)
        if _has_hatch_sess(cookies):
            return await _settle_and_validate_cookies(page, ctx, account_id, lease, cookies)

        cur_state, cur_detail = await _detect_page_state(page)
        if cur_state == "wrong_password":
            shot = await _save_screenshot(page, account_id, "wrong_password")
            return LoginResult(
                AccountStatus.WRONG_PASSWORD,
                cur_detail,
                screenshot_path=shot,
                is_risk_event=False,
            )
        if cur_state == "verify":
            shot = await _save_screenshot(page, account_id, "post_pwd_verify")
            return LoginResult(AccountStatus.NEED_VERIFY, cur_detail, screenshot_path=shot, is_risk_event=True)
        if cur_state == "2fa":
            if mail_url:
                switched, new_st, new_dt, fresh_base = await _try_switch_2fa_to_email(
                    page=page,
                    mail_url=mail_url,
                    mail_client=mail_client,
                    baseline=baseline,
                    log=log,
                    email=email,
                    proxy_url=lease.proxy_url,
                    browser_channel=browser_channel,
                )
                if switched:
                    return await _complete_otp_login(
                        page=page,
                        ctx=ctx,
                        account_id=account_id,
                        mail_url=mail_url,
                        baseline=fresh_base,
                        lease=lease,
                        mail_client=mail_client,
                        mail_timeout=mail_timeout,
                        mail_interval=mail_interval,
                        cancel_event=cancel_event,
                        log=log,
                        email=email,
                        browser_channel=browser_channel,
                    )
                if new_st == "verify":
                    shot = await _save_screenshot(page, account_id, "post_pwd_2fa_verify")
                    return LoginResult(AccountStatus.NEED_VERIFY, new_dt, screenshot_path=shot, is_risk_event=True)
                if new_st == "banned":
                    shot = await _save_screenshot(page, account_id, "post_pwd_2fa_banned")
                    return LoginResult(AccountStatus.INVALID_OR_BANNED, new_dt, screenshot_path=shot, is_risk_event=False)
                cur_detail = new_dt or cur_detail
            shot = await _save_screenshot(page, account_id, "post_pwd_2fa")
            return LoginResult(AccountStatus.NEED_2FA, cur_detail, screenshot_path=shot, is_risk_event=False)
        if cur_state == "banned":
            shot = await _save_screenshot(page, account_id, "post_pwd_banned")
            return LoginResult(AccountStatus.INVALID_OR_BANNED, cur_detail, screenshot_path=shot, is_risk_event=False)
        if cur_state == "otp_prompt":
            if mail_url:
                await log("info", "密码已通过，触发异地二次邮箱验证，自动使用备用接码链接...")
                return await _complete_otp_login(
                    page=page,
                    ctx=ctx,
                    account_id=account_id,
                    mail_url=mail_url,
                    baseline=baseline,
                    lease=lease,
                    mail_client=mail_client,
                    mail_timeout=mail_timeout,
                    mail_interval=mail_interval,
                    cancel_event=cancel_event,
                    log=log,
                    email=email,
                    browser_channel=browser_channel,
                )
            shot = await _save_screenshot(page, account_id, "pwd_need_email_code")
            return LoginResult(
                AccountStatus.NEED_VERIFY,
                "提交密码后页面要求邮箱验证码，但该账号未提供接码链接",
                screenshot_path=shot,
                is_risk_event=False,
            )

        # After a few seconds still on password screen, check for generic inline alert text
        if tick >= 3 and cur_state == "password_prompt":
            try:
                err_text = await page.evaluate(
                    """() => {
                        const alerts = Array.from(document.querySelectorAll('[role="alert"], .error, [data-error]'));
                        return alerts.map(a => (a.innerText || '').trim()).filter(Boolean).join(' | ');
                    }"""
                )
            except Exception:
                err_text = ""
            if err_text:
                low_err = err_text.lower()
                shot = await _save_screenshot(page, account_id, "pwd_error")
                if any(k in low_err for k in ("password", "incorrect", "wrong", "invalid", "match", "密码")):
                    return LoginResult(
                        AccountStatus.WRONG_PASSWORD,
                        f"密码校验失败: {err_text}",
                        screenshot_path=shot,
                        is_risk_event=False,
                    )
                if any(k in low_err for k in ("too many", "try again", "verify", "robot", "captcha")):
                    return LoginResult(
                        AccountStatus.NEED_VERIFY,
                        f"密码登录触发风控: {err_text}",
                        screenshot_path=shot,
                        is_risk_event=True,
                    )
                return LoginResult(
                    AccountStatus.UNKNOWN_ERROR,
                    f"密码提交提示异常: {err_text}",
                    screenshot_path=shot,
                    is_risk_event=False,
                )

    cur_state, cur_detail = await _detect_page_state(page)
    shot = await _save_screenshot(page, account_id, "post_pwd_no_cookie")
    if cur_state == "wrong_password":
        return LoginResult(AccountStatus.WRONG_PASSWORD, cur_detail, screenshot_path=shot, is_risk_event=False)
    if cur_state == "verify":
        return LoginResult(AccountStatus.NEED_VERIFY, cur_detail, screenshot_path=shot, is_risk_event=True)
    if cur_state == "banned":
        return LoginResult(AccountStatus.INVALID_OR_BANNED, cur_detail, screenshot_path=shot, is_risk_event=False)
    return LoginResult(
        AccountStatus.UNKNOWN_ERROR,
        f"提交密码后未提取到 hatch_sess ({cur_detail})",
        screenshot_path=shot,
    )


async def login_account_auto(
    account: dict[str, Any],
    lease: ProxyLease,
    settings: dict[str, Any],
    mail_client: MailClient,
    cancel_event: asyncio.Event | None = None,
    log: LogCallback = _noop_log,
) -> LoginResult:
    """Execute adaptive automated login (password / email OTP / hybrid) for one Muse account."""
    account_id = int(account["id"])
    email = str(account["email"])
    mail_url = str(account.get("mail_url") or "").strip()
    password = str(account.get("password") or "").strip()
    hybrid_pref = str(settings.get("hybrid_login_preference") or "password_first")

    if not mail_url and not password:
        return LoginResult(
            status=AccountStatus.UNKNOWN_ERROR,
            reason="账号缺少密码与接码链接，无法执行登录",
            is_risk_event=False,
        )

    headless = bool(settings.get("headless", False))
    channel = str(settings.get("browser_channel") or "chrome")
    mail_timeout = int(settings.get("mail_poll_timeout_sec", 75))
    mail_interval = int(settings.get("mail_poll_interval_sec", 3))
    viewport = random.choice(VIEWPORTS)

    # Step 0: Pre-check mailbox baseline before touching muse.ai (when mail_url is present)
    # On-demand L2 browser sniffing: enabled for mail-only / mail_first / already-learned domains;
    # skipped during pre-check for unlearned password_first hybrid accounts until OTP is actually needed.
    baseline: MailSnapshot | None = None
    if mail_url:
        allow_precheck_browser = (
            (not password)
            or (hybrid_pref == "mail_first")
            or await mail_client.has_learned_rule(mail_url)
        )
        try:
            baseline = await mail_client.fetch_snapshot(
                mail_url,
                email=email,
                proxy_url=lease.proxy_url,
                allow_browser=allow_precheck_browser,
                browser_channel=channel,
            )
            if baseline.learned_template:
                await log("info", f"已自动学习新接码站点接口模板并缓存复用 ({baseline.resolved_via})")
        except Exception as exc:
            await log("warn", f"接码基线预检失败（将继续尝试）: {str(exc)[:80]}")

        if baseline and baseline.is_gated:
            if not password:
                return LoginResult(
                    status=AccountStatus.NEED_VERIFY,
                    reason=f"接码页触发人机验证或鉴权墙（未绕过）: {baseline.gate_reason}",
                    is_risk_event=False,
                )
            await log("warn", f"备用接码页触发验证墙 ({baseline.gate_reason})，将优先尝试密码直登")

        if baseline and baseline.is_invalid_mailbox:
            if not password:
                return LoginResult(
                    status=AccountStatus.INVALID_OR_BANNED,
                    reason=f"接码邮箱不可用: {baseline.invalid_reason}",
                    is_risk_event=False,
                )
            await log("warn", f"备用接码邮箱提示不可用 ({baseline.invalid_reason})，将优先尝试密码直登")

        if baseline and baseline.is_suspended_notice and settings.get("skip_suspended_mail_precheck", True):
            low_body = (baseline.body_text or "").lower()
            if "confirm you're human" in low_body or "confirm it's you" in low_body or "30 days" in low_body:
                return LoginResult(
                    status=AccountStatus.NEED_VERIFY,
                    reason=f"邮箱预检发现 Meta 人机验证/30天申诉邮件 ({baseline.timestamp})，已跳过防触发风控",
                    is_risk_event=False,
                )
            return LoginResult(
                status=AccountStatus.INVALID_OR_BANNED,
                reason=f"邮箱预检发现 Meta 封禁/异常邮件: {baseline.subject} ({baseline.timestamp})",
                is_risk_event=False,
            )

    browser: Browser | None = None
    try:
        async with async_playwright() as p:
            browser = await _launch_browser(p, channel=channel, headless=headless, proxy_url=lease.proxy_url)
            ctx = await browser.new_context(
                viewport=viewport,
                locale=lease.locale,
                timezone_id=lease.timezone_id,
            )
            page = await ctx.new_page()

            mode_hint = ""
            if password and mail_url:
                mode_hint = f" (混合策略: {'优先接码' if hybrid_pref == 'mail_first' else '优先密码'})"
            await log("info", f"通过节点 [{lease.name}] 打开 muse.ai{mode_hint}")
            await page.goto(DEFAULT_MUSE_URL, wait_until="domcontentloaded", timeout=35000)
            await page.wait_for_timeout(random.randint(2200, 3800))

            if cancel_event and cancel_event.is_set():
                return LoginResult(status=AccountStatus.PENDING, reason="任务已停止")

            # Locate email input (if hidden behind Continue with email / Log in button, click first)
            email_loc = page.locator('input[type="email"], input[placeholder*="email" i], input[aria-label*="email" i]')
            if await email_loc.count() == 0:
                await _click_first_visible(
                    page,
                    (
                        'button:has-text("Continue with email")',
                        'a:has-text("Continue with email")',
                        'button:has-text("Log in")',
                        'a:has-text("Log in")',
                    ),
                )
                await page.wait_for_timeout(random.randint(1500, 2500))

            if await email_loc.count() == 0:
                state, detail = await _detect_page_state(page)
                shot = await _save_screenshot(page, account_id, "no_email_input")
                if state == "verify":
                    return LoginResult(AccountStatus.NEED_VERIFY, detail, screenshot_path=shot, is_risk_event=True)
                if state == "banned":
                    return LoginResult(AccountStatus.INVALID_OR_BANNED, detail, screenshot_path=shot, is_risk_event=False)
                return LoginResult(AccountStatus.UNKNOWN_ERROR, f"未找到邮箱输入框 ({detail})", screenshot_path=shot)

            await email_loc.first.click()
            await page.wait_for_timeout(random.randint(250, 550))
            await email_loc.first.fill("")
            await email_loc.first.type(email, delay=random.randint(45, 90))
            await page.wait_for_timeout(random.randint(400, 900))

            cont_clicked = await _click_first_visible(
                page,
                (
                    'button[type="submit"]:has-text("Continue")',
                    'button:has-text("Continue")',
                    'button[type="submit"]:has-text("Next")',
                    'button[type="submit"]',
                ),
            )
            if not cont_clicked:
                await email_loc.first.press("Enter")
            await log("info", "已提交邮箱，等待登录验证方式...")

            # Wait up to 15s for state transition out of landing
            state = "landing"
            detail = ""
            for _ in range(15):
                await page.wait_for_timeout(1000)
                state, detail = await _detect_page_state(page)
                if state != "landing":
                    break
                err_text = await page.evaluate(
                    """() => {
                        const alerts = Array.from(document.querySelectorAll('[role="alert"], .error, [data-error]'));
                        return alerts.map(a => (a.innerText || '').trim()).filter(Boolean).join(' | ');
                    }"""
                )
                if err_text:
                    low_err = err_text.lower()
                    shot = await _save_screenshot(page, account_id, "email_error")
                    if any(k in low_err for k in ("too many", "try again", "verify", "robot", "captcha")):
                        return LoginResult(AccountStatus.NEED_VERIFY, f"发码风控: {err_text}", screenshot_path=shot, is_risk_event=True)
                    return LoginResult(AccountStatus.INVALID_OR_BANNED, f"邮箱校验失败: {err_text}", screenshot_path=shot)

            if state == "logged_in":
                cookies = await _extract_muse_cookies(ctx)
                if _has_hatch_sess(cookies):
                    return await _settle_and_validate_cookies(page, ctx, account_id, lease, cookies)

            if state == "verify":
                shot = await _save_screenshot(page, account_id, "verify")
                return LoginResult(AccountStatus.NEED_VERIFY, detail, screenshot_path=shot, is_risk_event=True)
            if state == "2fa":
                if mail_url:
                    switched, new_st, new_dt, fresh_base = await _try_switch_2fa_to_email(
                        page=page,
                        mail_url=mail_url,
                        mail_client=mail_client,
                        baseline=baseline,
                        log=log,
                        email=email,
                        proxy_url=lease.proxy_url,
                        browser_channel=channel,
                    )
                    if switched:
                        return await _complete_otp_login(
                            page=page,
                            ctx=ctx,
                            account_id=account_id,
                            mail_url=mail_url,
                            baseline=fresh_base,
                            lease=lease,
                            mail_client=mail_client,
                            mail_timeout=mail_timeout,
                            mail_interval=mail_interval,
                            cancel_event=cancel_event,
                            log=log,
                            email=email,
                            browser_channel=channel,
                        )
                    if new_st == "verify":
                        shot = await _save_screenshot(page, account_id, "2fa_verify")
                        return LoginResult(AccountStatus.NEED_VERIFY, new_dt, screenshot_path=shot, is_risk_event=True)
                    if new_st == "banned":
                        shot = await _save_screenshot(page, account_id, "2fa_banned")
                        return LoginResult(AccountStatus.INVALID_OR_BANNED, new_dt, screenshot_path=shot, is_risk_event=False)
                    detail = new_dt or detail
                shot = await _save_screenshot(page, account_id, "2fa")
                return LoginResult(AccountStatus.NEED_2FA, detail, screenshot_path=shot, is_risk_event=False)
            if state == "banned":
                shot = await _save_screenshot(page, account_id, "banned")
                return LoginResult(AccountStatus.INVALID_OR_BANNED, detail, screenshot_path=shot, is_risk_event=False)

            action = choose_auth_action(
                state=state,
                has_password=bool(password),
                has_mail_url=bool(mail_url),
                hybrid_preference=hybrid_pref,
            )

            if action == "switch_to_password":
                switched, new_state, new_detail = await _try_switch_to_password(page, log)
                if switched:
                    state, detail = new_state, new_detail
                    action = "use_password"
                elif new_state in ("verify", "banned", "2fa"):
                    shot = await _save_screenshot(page, account_id, f"switch_pwd_{new_state}")
                    if new_state == "verify":
                        return LoginResult(AccountStatus.NEED_VERIFY, new_detail, screenshot_path=shot, is_risk_event=True)
                    if new_state == "2fa":
                        return LoginResult(AccountStatus.NEED_2FA, new_detail, screenshot_path=shot, is_risk_event=False)
                    return LoginResult(AccountStatus.INVALID_OR_BANNED, new_detail, screenshot_path=shot, is_risk_event=False)
                elif mail_url:
                    await log("info", "页面未提供密码登录入口，自动回退至邮箱接码流程")
                    action = "use_otp"
                else:
                    shot = await _save_screenshot(page, account_id, "no_pwd_entry")
                    return LoginResult(
                        AccountStatus.NEED_VERIFY,
                        "页面要求邮箱验证码且未找到密码登录入口，该账号未提供接码链接",
                        screenshot_path=shot,
                        is_risk_event=False,
                    )

            elif action == "switch_to_otp":
                switched, new_state, new_detail = await _try_switch_to_otp(page, log)
                if switched:
                    state, detail = new_state, new_detail
                    action = "use_otp"
                elif new_state in ("verify", "banned", "2fa"):
                    shot = await _save_screenshot(page, account_id, f"switch_otp_{new_state}")
                    if new_state == "verify":
                        return LoginResult(AccountStatus.NEED_VERIFY, new_detail, screenshot_path=shot, is_risk_event=True)
                    if new_state == "2fa":
                        return LoginResult(AccountStatus.NEED_2FA, new_detail, screenshot_path=shot, is_risk_event=False)
                    return LoginResult(AccountStatus.INVALID_OR_BANNED, new_detail, screenshot_path=shot, is_risk_event=False)
                elif password:
                    await log("info", "页面未提供邮箱验证码切换入口，自动回退至密码登录")
                    action = "use_password"
                else:
                    shot = await _save_screenshot(page, account_id, "password_only")
                    return LoginResult(
                        AccountStatus.NEED_VERIFY,
                        "页面要求密码登录且无邮箱验证码入口，该账号未提供密码",
                        screenshot_path=shot,
                        is_risk_event=False,
                    )

            if action == "use_password":
                return await _complete_password_login(
                    page=page,
                    ctx=ctx,
                    account_id=account_id,
                    password=password,
                    mail_url=mail_url,
                    baseline=baseline,
                    lease=lease,
                    mail_client=mail_client,
                    mail_timeout=mail_timeout,
                    mail_interval=mail_interval,
                    cancel_event=cancel_event,
                    log=log,
                    email=email,
                    browser_channel=channel,
                )

            if action == "use_otp":
                return await _complete_otp_login(
                    page=page,
                    ctx=ctx,
                    account_id=account_id,
                    mail_url=mail_url,
                    baseline=baseline,
                    lease=lease,
                    mail_client=mail_client,
                    mail_timeout=mail_timeout,
                    mail_interval=mail_interval,
                    cancel_event=cancel_event,
                    log=log,
                    email=email,
                    browser_channel=channel,
                )

            shot = await _save_screenshot(page, account_id, "unexpected_after_email")
            return LoginResult(AccountStatus.UNKNOWN_ERROR, f"提交邮箱后页面异常: {detail}", screenshot_path=shot)

    except Exception as exc:
        msg = str(exc)
        low = msg.lower()
        if any(h in low for h in PROXY_ERROR_HINTS):
            return LoginResult(
                status=AccountStatus.PROXY_ERROR,
                reason=f"代理/网络异常 ({lease.name}): {msg[:180]}",
                is_risk_event=False,
            )
        return LoginResult(
            status=AccountStatus.UNKNOWN_ERROR,
            reason=f"自动化执行异常: {msg[:200]}",
            is_risk_event=False,
        )
    finally:
        if browser is not None:
            try:
                await browser.close()
            except Exception:
                pass


async def login_account_human_assist(
    account: dict[str, Any],
    lease: ProxyLease,
    settings: dict[str, Any],
    mail_client: MailClient,
    log: LogCallback = _noop_log,
    max_wait_sec: int = 300,
) -> LoginResult:
    """Open a visible Chrome window so the user can manually pass verification; auto-harvests cookies on login."""
    account_id = int(account["id"])
    email = str(account["email"])
    mail_url = str(account.get("mail_url") or "").strip()
    password = str(account.get("password") or "").strip()
    channel = str(settings.get("browser_channel") or "chrome")

    baseline: MailSnapshot | None = None
    if mail_url:
        try:
            baseline = await mail_client.fetch_snapshot(
                mail_url,
                email=email,
                proxy_url=lease.proxy_url,
                allow_browser=False,
                browser_channel=channel,
            )
        except Exception:
            pass

    browser: Browser | None = None
    try:
        async with async_playwright() as p:
            browser = await _launch_browser(p, channel=channel, headless=False, proxy_url=lease.proxy_url)
            ctx = await browser.new_context(
                viewport={"width": 1280, "height": 860},
                locale=lease.locale,
                timezone_id=lease.timezone_id,
            )
            page = await ctx.new_page()
            await log("info", f"[人工辅助] 已为 {email} 打开有头浏览器 (节点: {lease.name})，请在窗口中完成验证/登录")
            await page.goto(DEFAULT_MUSE_URL, wait_until="domcontentloaded", timeout=35000)
            await page.wait_for_timeout(2000)

            # Convenience: pre-fill email if input is visible
            try:
                email_loc = page.locator('input[type="email"], input[placeholder*="email" i], input[aria-label*="email" i]')
                if await email_loc.count() > 0 and await email_loc.first.is_visible():
                    await email_loc.first.fill(email)
            except Exception:
                pass

            loop = asyncio.get_running_loop()
            deadline = loop.time() + max_wait_sec
            last_logged_code = baseline.code if baseline else None
            password_prefilled = False

            while loop.time() < deadline:
                if page.is_closed():
                    return LoginResult(
                        status=AccountStatus.NEED_VERIFY,
                        reason="人工辅助窗口已手动关闭，未完成登录",
                    )

                try:
                    cookies = await _extract_muse_cookies(ctx)
                    url_low = (page.url or "").lower()
                    if _has_hatch_sess(cookies) and "checkpoint" not in url_low and "auth.meta.com" not in url_low:
                        await page.wait_for_timeout(3000)
                        cookies = await _extract_muse_cookies(ctx)
                        if _has_hatch_sess(cookies):
                            by_name = {c["name"]: c["value"] for c in cookies}
                            hdr = "; ".join(f"{k}={v}" for k, v in by_name.items())
                            ok, val_msg, val_kind = await _validate_cookies_http_detailed("", hdr, lease.proxy_url)
                            if ok:
                                return LoginResult(
                                    status=AccountStatus.SUCCESS,
                                    reason=f"人工辅助登录成功 | 复检: {val_msg}",
                                    cookies=cookies,
                                    cookie_valid=1,
                                )
                            if val_kind == "vm_disabled":
                                return LoginResult(
                                    status=AccountStatus.INVALID_OR_BANNED,
                                    reason=f"人工辅助检测账号工作区已停用: {val_msg}",
                                )
                            # Otherwise (e.g. checkpoint_required / unavailable), keep browser open so user can finish checkpoint!
                except Exception:
                    return LoginResult(
                        status=AccountStatus.NEED_VERIFY,
                        reason="人工辅助浏览器已关闭，未提取到 Cookie",
                    )

                # Convenience: auto-prefill password once when password box appears (never logged)
                if password and not password_prefilled:
                    try:
                        pwd_loc = page.locator('input[type="password"]:visible')
                        if await pwd_loc.count() > 0:
                            cur_val = await pwd_loc.first.input_value()
                            if not cur_val:
                                await pwd_loc.first.fill(password)
                                password_prefilled = True
                                await log("info", "[人工辅助] 检测到密码框，已自动预填密码（请核对后继续）")
                    except Exception:
                        pass

                # Helpful log if a fresh email code arrives while the user is interacting
                if mail_url:
                    try:
                        snap = await mail_client.fetch_snapshot(
                            mail_url,
                            email=email,
                            proxy_url=lease.proxy_url,
                            allow_browser=False,
                            browser_channel=channel,
                        )
                        if snap.code and snap.code != last_logged_code:
                            last_logged_code = snap.code
                            await log("success", f"[人工辅助] 检测到 {email} 收到新验证码: {snap.code}")
                    except Exception:
                        pass

                await asyncio.sleep(2.5)

            shot = await _save_screenshot(page, account_id, "assist_timeout")
            return LoginResult(
                status=AccountStatus.NEED_VERIFY,
                reason=f"人工辅助等待超时 ({max_wait_sec}s)",
                screenshot_path=shot,
            )
    except Exception as exc:
        return LoginResult(
            status=AccountStatus.UNKNOWN_ERROR,
            reason=f"人工辅助异常: {str(exc)[:180]}",
        )
    finally:
        if browser is not None:
            try:
                await browser.close()
            except Exception:
                pass
