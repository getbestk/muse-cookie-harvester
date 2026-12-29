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
)

TWO_FA_TEXT_HINTS = (
    "two-factor authentication",
    "authenticator app",
    "authentication app",
    "login approvals",
    "enter the code from your phone",
    "text message (sms)",
    "sent a code to your phone",
    "whatsapp",
    "use a recovery code",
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


async def _detect_page_state(page: Page) -> tuple[str, str]:
    """Inspect current URL, title, visible text, and iframes.

    Returns `(state_kind, detail)` where `state_kind` is one of:
    `logged_in`, `otp_prompt`, `password_prompt`, `verify`, `2fa`, `banned`, `landing`, `unknown`.
    """
    url = (page.url or "").lower()
    try:
        title = (await page.title() or "").strip()
    except Exception:
        title = ""

    try:
        info = await page.evaluate(
            """() => {
                const text = (document.body ? document.body.innerText : '').slice(0, 3000);
                const iframes = Array.from(document.querySelectorAll('iframe')).map(f => (f.src || f.title || '').toLowerCase());
                const hasOtp = !!document.querySelector('input[autocomplete="one-time-code"], input[aria-label*="security code" i], input[aria-label*="6-digit" i], input[inputmode="numeric"]');
                const hasEmail = !!document.querySelector('input[placeholder*="email" i], input[aria-label*="email" i]');
                const hasPwd = !!document.querySelector('input[type="password"]');
                return { text, iframes, hasOtp, hasEmail, hasPwd };
            }"""
        )
    except Exception:
        return "unknown", f"url={url}"

    text: str = info.get("text") or ""
    low = text.lower()
    iframes: list[str] = info.get("iframes") or []

    # Check if already on chat workspace
    if "muse.ai" in url and ("chat" in title.lower() or ("chats" in low and "muse" in low and not info.get("hasEmail"))):
        return "logged_in", f"title={title}"

    # Check captcha / checkpoint iframes or URLs
    if any(k in url for k in ("checkpoint", "challenge", "captcha", "verify", "blocked")):
        return "verify", f"风控/验证跳转: {page.url}"
    if any(any(k in src for k in ("captcha", "arkose", "turnstile", "funcaptcha", "challenge")) for src in iframes):
        return "verify", "检测到人机验证组件 (CAPTCHA/Challenge)"

    for hint in VERIFY_TEXT_HINTS:
        if hint in low:
            return "verify", f"页面触发验证提示: {hint}"

    for hint in BANNED_OR_INVALID_HINTS:
        if hint in low:
            return "banned", f"账号失效或受限: {hint}"

    for hint in TWO_FA_TEXT_HINTS:
        if hint in low:
            return "2fa", f"需要额外两步验证: {hint}"

    if info.get("hasOtp") or "enter your code" in low or "code we sent" in low or "6-digit" in low:
        return "otp_prompt", "等待邮箱验证码"

    if info.get("hasPwd"):
        return "password_prompt", "页面要求输入密码"

    if info.get("hasEmail"):
        return "landing", "位于邮箱输入页"

    snippet = re.sub(r"\s+", " ", text)[:160]
    return "unknown", f"url={page.url} | {snippet}"


async def validate_cookies_http(
    cookies_json: str,
    cookie_header: str,
    proxy_url: str,
) -> tuple[bool, str]:
    """Validate stored Muse cookies via `GET https://muse.ai/api/session`."""
    header = cookie_header.strip()
    if not header and cookies_json:
        try:
            items = json.loads(cookies_json)
            by_name = {c["name"]: c["value"] for c in items if c.get("name") and c.get("value")}
            header = "; ".join(f"{k}={v}" for k, v in by_name.items())
        except Exception:
            pass
    if not header or "hatch_sess=" not in header:
        return False, "缺少 hatch_sess"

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
                    status_str = data.get("status") or "ok"
                    vm_id = data.get("vm_id") or ""
                    return True, f"有效 (status={status_str}{', vm=' + vm_id[:8] if vm_id else ''})"
                except Exception:
                    return True, "有效 (HTTP 200)"
            if resp.status_code in (401, 403):
                return False, f"已失效 (HTTP {resp.status_code})"
            return False, f"校验异常 (HTTP {resp.status_code})"
    except Exception as exc:
        return False, f"校验网络错误: {str(exc)[:100]}"


async def login_account_auto(
    account: dict[str, Any],
    lease: ProxyLease,
    settings: dict[str, Any],
    mail_client: MailClient,
    cancel_event: asyncio.Event | None = None,
    log: LogCallback = _noop_log,
) -> LoginResult:
    """Execute automated anti-detect email-OTP login for one Muse account."""
    account_id = int(account["id"])
    email = str(account["email"])
    mail_url = str(account["mail_url"])

    # Step 0: Pre-check mailbox baseline before touching proxy/browser
    baseline: MailSnapshot | None = None
    try:
        baseline = await mail_client.fetch_snapshot(mail_url)
    except Exception as exc:
        await log("warn", f"接码基线预检失败（将继续尝试）: {str(exc)[:80]}")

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

    headless = bool(settings.get("headless", False))
    channel = str(settings.get("browser_channel") or "chrome")
    mail_timeout = int(settings.get("mail_poll_timeout_sec", 75))
    mail_interval = int(settings.get("mail_poll_interval_sec", 3))
    viewport = random.choice(VIEWPORTS)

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

            await log("info", f"通过节点 [{lease.name}] 打开 muse.ai")
            await page.goto(DEFAULT_MUSE_URL, wait_until="domcontentloaded", timeout=35000)
            await page.wait_for_timeout(random.randint(2200, 3800))

            if cancel_event and cancel_event.is_set():
                return LoginResult(status=AccountStatus.PENDING, reason="任务已停止")

            # Locate email input (if hidden behind Log in button, click Log in first)
            email_loc = page.locator('input[placeholder*="email" i], input[aria-label*="email" i]')
            if await email_loc.count() == 0:
                login_btn = page.locator('button:has-text("Log in"), a:has-text("Log in")')
                if await login_btn.count() > 0:
                    await login_btn.first.click()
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

            # Click Continue
            cont_btn = page.locator('button[type="submit"]:has-text("Continue"), button:has-text("Continue")').first
            await cont_btn.click()
            await log("info", "已提交邮箱，等待页面跳转至验证码输入")

            # Wait up to 15s for state transition out of landing
            state = "landing"
            detail = ""
            for _ in range(15):
                await page.wait_for_timeout(1000)
                state, detail = await _detect_page_state(page)
                if state != "landing":
                    break
                # Check inline error message on landing page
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

            # If password screen appeared, check if "Try another way" / "Log in with code" is available
            if state == "password_prompt":
                alt = page.locator('button:has-text("Try another way"), button:has-text("Email code"), button:has-text("Send code"), button:has-text("Log in with code")')
                if await alt.count() > 0:
                    await alt.first.click()
                    await page.wait_for_timeout(3000)
                    state, detail = await _detect_page_state(page)

            if state == "verify":
                shot = await _save_screenshot(page, account_id, "verify")
                return LoginResult(AccountStatus.NEED_VERIFY, detail, screenshot_path=shot, is_risk_event=True)
            if state == "2fa":
                shot = await _save_screenshot(page, account_id, "2fa")
                return LoginResult(AccountStatus.NEED_2FA, detail, screenshot_path=shot, is_risk_event=False)
            if state == "banned":
                shot = await _save_screenshot(page, account_id, "banned")
                return LoginResult(AccountStatus.INVALID_OR_BANNED, detail, screenshot_path=shot, is_risk_event=False)
            if state == "password_prompt":
                shot = await _save_screenshot(page, account_id, "password_only")
                return LoginResult(AccountStatus.NEED_2FA, "账号要求密码登录且无邮箱验证码入口", screenshot_path=shot)
            if state != "otp_prompt":
                shot = await _save_screenshot(page, account_id, "unexpected_after_email")
                return LoginResult(AccountStatus.UNKNOWN_ERROR, f"提交邮箱后页面异常: {detail}", screenshot_path=shot)

            # Step 2: Poll mail API for fresh 6-digit login code
            await log("info", f"已进入验证码页，轮询接码中 (超时 {mail_timeout}s)...")
            code, snap = await mail_client.wait_for_new_code(
                mail_url=mail_url,
                baseline=baseline,
                timeout_sec=mail_timeout,
                interval_sec=mail_interval,
                cancel_event=cancel_event,
            )
            if cancel_event and cancel_event.is_set():
                return LoginResult(status=AccountStatus.PENDING, reason="任务已停止")

            if not code:
                shot = await _save_screenshot(page, account_id, "mail_timeout")
                extra = f" (最新邮件: {snap.subject})" if (snap and snap.subject) else ""
                return LoginResult(
                    status=AccountStatus.MAIL_TIMEOUT,
                    reason=f"等待 {mail_timeout}s 未收到新验证码{extra}",
                    screenshot_path=shot,
                    is_risk_event=False,
                )

            await log("info", f"收到验证码 {code}，正在填入登录...")
            otp_loc = page.locator(
                'input[autocomplete="one-time-code"], '
                'input[aria-label*="security code" i], '
                'input[aria-label*="6-digit" i], '
                'input[inputmode="numeric"]'
            )
            cnt = await otp_loc.count()
            if cnt == 1:
                await otp_loc.first.click()
                await page.wait_for_timeout(random.randint(200, 450))
                await otp_loc.first.type(code, delay=random.randint(60, 115))
            elif cnt >= 6:
                for idx, ch in enumerate(code):
                    await otp_loc.nth(idx).fill(ch)
                    await page.wait_for_timeout(random.randint(50, 110))
            else:
                fallback_in = page.locator('input:not([type="hidden"]):not([type="checkbox"])').first
                await fallback_in.click()
                await fallback_in.type(code, delay=random.randint(60, 115))

            # Muse auto-submits once 6 digits are entered; wait briefly then click Next only if still enabled
            await page.wait_for_timeout(1800)
            submit_btn = page.locator('button[data-pel-click="login_otp_confirm_click"], button[type="submit"]:has-text("Next"), button[type="submit"]:has-text("Continue")')
            if await submit_btn.count() > 0:
                try:
                    if await submit_btn.first.is_enabled():
                        await submit_btn.first.click(timeout=3000)
                except Exception:
                    pass

            # Step 3: Wait up to 25s for bootstrap redirect & hatch_sess cookie
            harvested: list[dict[str, Any]] = []
            for _ in range(25):
                await page.wait_for_timeout(1000)
                cookies = await _extract_muse_cookies(ctx)
                if _has_hatch_sess(cookies):
                    # Wait up to 7s for hatch_vml / hatch_gw to finish settling after /api/session bootstrap
                    for _ in range(7):
                        names = {c.get("name") for c in cookies}
                        if "hatch_vml" in names and "hatch_gw" in names:
                            break
                        await page.wait_for_timeout(1000)
                        cookies = await _extract_muse_cookies(ctx)
                    harvested = cookies
                    break

                cur_state, cur_detail = await _detect_page_state(page)
                if cur_state == "verify":
                    shot = await _save_screenshot(page, account_id, "post_otp_verify")
                    return LoginResult(AccountStatus.NEED_VERIFY, cur_detail, screenshot_path=shot, is_risk_event=True)
                if cur_state == "2fa":
                    shot = await _save_screenshot(page, account_id, "post_otp_2fa")
                    return LoginResult(AccountStatus.NEED_2FA, cur_detail, screenshot_path=shot)
                if cur_state == "banned":
                    shot = await _save_screenshot(page, account_id, "post_otp_banned")
                    return LoginResult(AccountStatus.INVALID_OR_BANNED, cur_detail, screenshot_path=shot)

            if not _has_hatch_sess(harvested):
                cur_state, cur_detail = await _detect_page_state(page)
                shot = await _save_screenshot(page, account_id, "no_cookie")
                if cur_state == "verify":
                    return LoginResult(AccountStatus.NEED_VERIFY, cur_detail, screenshot_path=shot, is_risk_event=True)
                if cur_state == "banned":
                    return LoginResult(AccountStatus.INVALID_OR_BANNED, cur_detail, screenshot_path=shot)
                return LoginResult(
                    AccountStatus.UNKNOWN_ERROR,
                    f"提交验证码后未提取到 hatch_sess ({cur_detail})",
                    screenshot_path=shot,
                )

            # Validate harvested cookie via /api/session
            by_name = {c["name"]: c["value"] for c in harvested}
            hdr = "; ".join(f"{k}={v}" for k, v in by_name.items())
            ok, val_msg = await validate_cookies_http("", hdr, lease.proxy_url)
            core_found = [k for k in ("hatch_sess", "hatch_vml", "hatch_gw", "hatch_native_auth_device", "__Host-hatch_one_tap") if k in by_name]
            reason = f"提取成功 ({', '.join(core_found)}) | 复检: {val_msg}"
            return LoginResult(
                status=AccountStatus.SUCCESS,
                reason=reason,
                cookies=harvested,
                cookie_valid=1 if ok else 0,
                is_risk_event=False,
            )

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
    mail_url = str(account["mail_url"])
    channel = str(settings.get("browser_channel") or "chrome")

    baseline: MailSnapshot | None = None
    try:
        baseline = await mail_client.fetch_snapshot(mail_url)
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
                email_loc = page.locator('input[placeholder*="email" i], input[aria-label*="email" i]')
                if await email_loc.count() > 0:
                    await email_loc.first.fill(email)
            except Exception:
                pass

            loop = asyncio.get_running_loop()
            deadline = loop.time() + max_wait_sec
            last_logged_code = baseline.code if baseline else None

            while loop.time() < deadline:
                if page.is_closed():
                    return LoginResult(
                        status=AccountStatus.NEED_VERIFY,
                        reason="人工辅助窗口已手动关闭，未完成登录",
                    )

                try:
                    cookies = await _extract_muse_cookies(ctx)
                    if _has_hatch_sess(cookies):
                        await page.wait_for_timeout(3000)
                        cookies = await _extract_muse_cookies(ctx)
                        by_name = {c["name"]: c["value"] for c in cookies}
                        hdr = "; ".join(f"{k}={v}" for k, v in by_name.items())
                        ok, val_msg = await validate_cookies_http("", hdr, lease.proxy_url)
                        return LoginResult(
                            status=AccountStatus.SUCCESS,
                            reason=f"人工辅助登录成功 | 复检: {val_msg}",
                            cookies=cookies,
                            cookie_valid=1 if ok else 0,
                        )
                except Exception:
                    return LoginResult(
                        status=AccountStatus.NEED_VERIFY,
                        reason="人工辅助浏览器已关闭，未提取到 Cookie",
                    )

                # Helpful log if a fresh email code arrives while the user is interacting
                try:
                    snap = await mail_client.fetch_snapshot(mail_url)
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
