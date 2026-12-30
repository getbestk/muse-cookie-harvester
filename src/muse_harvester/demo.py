from __future__ import annotations

import asyncio
import random
from pathlib import Path
from typing import Any

from .config import DATA_DIR, SCREENSHOTS_DIR, ensure_dirs
from .db import Database, utc_now
from .models import AccountStatus, ParsedAccount
from .orchestrator import BatchOrchestrator, WorkerState
from .proxy_manager import ProxyLease, ProxyManager

DEMO_DB_PATH = DATA_DIR / "demo_muse_harvester.db"

DEMO_NODES = [
    {"name": "US-West-01", "node_type": "ss", "region": "US", "local_port": 21100, "enabled": True, "latency": 318},
    {"name": "US-East-02", "node_type": "hysteria2", "region": "US", "local_port": 21101, "enabled": True, "latency": 362},
    {"name": "JP-Tokyo-01", "node_type": "ss", "region": "JP", "local_port": 21102, "enabled": True, "latency": 236},
    {"name": "SG-Singapore-01", "node_type": "ss", "region": "SG", "local_port": 21103, "enabled": True, "latency": 274},
    {"name": "DE-Frankfurt-01", "node_type": "hysteria2", "region": "DE", "local_port": 21104, "enabled": True, "latency": 415},
    {"name": "GB-London-01", "node_type": "ss", "region": "GB", "local_port": 21105, "enabled": True, "latency": 442},
    {"name": "KR-Seoul-01", "node_type": "ss", "region": "KR", "local_port": 21106, "enabled": True, "latency": 258},
    {"name": "HK-Node-01", "node_type": "ss", "region": "HK", "local_port": 21107, "enabled": False, "latency": 195},
]

DEMO_ACCOUNTS = [
    ("alice.demo@example.com", "https://mail.example.com/a/alice.demo@example.com", "DemoPass#1001!", "batch_01.txt"),
    ("bob.demo@example.org", "https://mail.example.com/api/mail/demo-0002", "", "batch_01.txt"),
    ("carol.demo@example.net", "https://mail.example.com/api/mail/demo-0003", "", "batch_01.txt"),
    ("dave.demo@example.com", "", "DemoPass#1004!", "batch_01.txt"),
    ("erin.demo@example.org", "https://mail.example.com/a/erin.demo@example.org", "DemoPass#1005!", "batch_02.txt"),
    ("frank.demo@example.net", "https://mail.example.com/api/mail/demo-0006", "", "batch_02.txt"),
    ("grace.demo@example.com", "", "DemoPass#1007!", "batch_02.txt"),
    ("henry.demo@example.org", "https://mail.example.com/a/henry.demo@example.org", "DemoPass#1008!", "batch_02.txt"),
]

# Minimal valid 1x1 dark PNG fallback; replaced by nicer generated placeholder PNG if possible
_FALLBACK_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\x10\x14\x1c"
    b"\x00\x00\x00\x04\x00\x01\r\n\x2d\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _ensure_demo_screenshot() -> str:
    ensure_dirs()
    fname = "demo_verify_notice.png"
    target = SCREENSHOTS_DIR / fname
    if not target.exists():
        target.write_bytes(_FALLBACK_PNG)
    return fname


async def seed_demo_database(db: Database) -> None:
    """Populate the isolated demo SQLite DB with clean synthetic accounts, nodes, and logs."""
    await db.update_settings(
        {
            "concurrency": 2,
            "delay_min_sec": 2,
            "delay_max_sec": 4,
            "headless": False,
            "proxy_mode": "flclash_mihomo",
            "muse2api_url": "http://127.0.0.1:18610",
            "muse2api_admin_key": "m2a-demo-key",
        }
    )

    parsed = [
        ParsedAccount(email=email, mail_url=url, password=pwd, source_file=src)
        for email, url, pwd, src in DEMO_ACCOUNTS
    ]
    await db.import_accounts(parsed)
    rows = await db.list_accounts()
    shot = _ensure_demo_screenshot()

    # Seed initial mixed state: 2 success, 1 need_verify, 1 banned, 4 pending (ready to click Start!)
    await db.save_account_result(
        rows[0]["id"],
        AccountStatus.SUCCESS,
        reason="提取成功 (hatch_sess, hatch_vml, hatch_gw, __Host-hatch_one_tap) | 复检: 有效 (status=assigned, vm=8803a1c2)",
        cookies=[
            {"name": "hatch_sess", "value": "demo_hatch_sess_alice_token_0001", "domain": ".muse.ai", "path": "/"},
            {"name": "hatch_vml", "value": "demo_hatch_vml_alice_0001", "domain": ".muse.ai", "path": "/"},
            {"name": "hatch_gw", "value": "demo_hatch_gw_alice_0001", "domain": ".muse.ai", "path": "/"},
            {"name": "__Host-hatch_one_tap", "value": "demo_one_tap_alice_0001", "domain": "muse.ai", "path": "/"},
        ],
        proxy_node="US-West-01",
        cookie_valid=1,
    )
    await db.save_account_result(
        rows[1]["id"],
        AccountStatus.SUCCESS,
        reason="提取成功 (hatch_sess, hatch_vml, __Host-hatch_one_tap) | 复检: 有效 (status=assigned, vm=42be9f10)",
        cookies=[
            {"name": "hatch_sess", "value": "demo_hatch_sess_bob_token_0002", "domain": ".muse.ai", "path": "/"},
            {"name": "hatch_vml", "value": "demo_hatch_vml_bob_0002", "domain": ".muse.ai", "path": "/"},
            {"name": "__Host-hatch_one_tap", "value": "demo_one_tap_bob_0002", "domain": "muse.ai", "path": "/"},
        ],
        proxy_node="JP-Tokyo-01",
        cookie_valid=1,
    )
    await db.save_account_result(
        rows[2]["id"],
        AccountStatus.NEED_VERIFY,
        reason="邮箱预检发现 Meta 人机验证/30天申诉邮件，已自动跳过防触发风控",
        screenshot_path=shot,
        proxy_node="SG-Singapore-01",
    )
    await db.save_account_result(
        rows[3]["id"],
        AccountStatus.INVALID_OR_BANNED,
        reason="账号已停用或 Muse 已解除关联，自动标记跳过",
        screenshot_path=shot,
        proxy_node="DE-Frankfurt-01",
    )

    await db.upsert_proxy_nodes(DEMO_NODES)
    for n in DEMO_NODES:
        if n["enabled"]:
            await db.update_proxy_node_metrics(n["name"], latency_ms=n["latency"], inc_used=True)

    await db.add_event("[DEMO] 演示模式已启动：所有账号、Cookie 与代理节点均为脱敏模拟数据", level="info")
    await db.add_event("Mihomo Sidecar 就绪：7 个启用节点已映射至本地端口 21100-21106", level="info")
    await db.add_event("提取成功并复检 /api/session 200 OK", level="success", account_email="alice.demo@example.com", proxy_node="US-West-01")
    await db.add_event("邮箱预检发现验证通知，自动跳过保护节点信誉", level="warn", account_email="carol.demo@example.net", proxy_node="SG-Singapore-01")


class DemoProxyManager(ProxyManager):
    """Simulated multi-node proxy manager for safe screen recording without real subscriptions."""

    def __init__(self, db: Database) -> None:
        super().__init__(db, mihomo_bin=Path(__file__))
        self._mode = "flclash_mihomo"
        self._active_profile_path = "demo/subscription.yaml"
        self._sidecar_error = ""

    @property
    def sidecar_running(self) -> bool:
        return True

    async def reload(self) -> dict[str, Any]:
        self._nodes_by_name = {n["name"]: dict(n) for n in DEMO_NODES}
        self._sidecar_error = ""
        return self.status_summary

    async def test_node_latency(self, name: str, test_url: str = "https://muse.ai/") -> dict[str, Any]:
        await asyncio.sleep(random.uniform(0.25, 0.7))
        base = next((n["latency"] for n in DEMO_NODES if n["name"] == name), 350)
        ms = max(90, base + random.randint(-45, 55))
        await self.db.update_proxy_node_metrics(name, latency_ms=ms, last_error="")
        return {"name": name, "ok": True, "status_code": 200, "latency_ms": ms}

    async def acquire_lease(self, exclude_names: set[str] | None = None) -> ProxyLease | None:
        if not self._nodes_by_name:
            await self.reload()
        return await super().acquire_lease(exclude_names=exclude_names)


class DemoBatchOrchestrator(BatchOrchestrator):
    """Simulates realistic concurrent workers, OTP polling, risk skipping, and cookie validation."""

    async def _process_single_account(
        self,
        worker_id: int,
        acc: dict[str, Any],
        settings: dict[str, Any],
    ) -> None:
        ws: WorkerState = self._workers[worker_id]
        email = str(acc["email"])
        account_id = int(acc["id"])

        lease = await self.proxy_manager.acquire_lease()
        if not lease:
            return

        ws.status = "working"
        ws.email = email
        ws.proxy_node = lease.name
        ws.message = f"通过节点 [{lease.name}] 打开 muse.ai"
        ws.updated_at = utc_now()
        await self.db.mark_account_running(account_id, lease.name)
        await self._emit_log(ws.message, level="info", account_email=email, proxy_node=lease.name)
        self._broadcast_state()

        try:
            await asyncio.sleep(random.uniform(1.0, 1.8))
            if self._stop_event.is_set():
                return

            # Simulate 1 verify-skip on frank.demo so viewers see risk skipping live
            if "frank" in email.lower():
                shot = _ensure_demo_screenshot()
                reason = "检测到 Meta 安全验证提示，自动截图标记并跳过"
                await self.db.save_account_result(
                    account_id,
                    AccountStatus.NEED_VERIFY,
                    reason=reason,
                    screenshot_path=shot,
                    proxy_node=lease.name,
                )
                await self.proxy_manager.report_node_risk(lease.name, reason)
                await self._emit_log(f"触发风控跳过 [need_verify]: {reason}", level="warn", account_email=email, proxy_node=lease.name)
                self.event_bus.publish("account_updated", {"id": account_id, "status": AccountStatus.NEED_VERIFY.value})
                return

            has_pwd = bool(str(acc.get("password") or "").strip())
            has_mail = bool(str(acc.get("mail_url") or "").strip())
            pref = str(settings.get("hybrid_login_preference") or "password_first")
            if has_pwd and (not has_mail or pref == "password_first"):
                ws.message = "已提交邮箱，点击 Enter password instead 切至密码直登..."
                ws.updated_at = utc_now()
                await self._emit_log(ws.message, level="info", account_email=email, proxy_node=lease.name)
                self._broadcast_state()
                await asyncio.sleep(random.uniform(1.2, 1.8))

                if self._stop_event.is_set():
                    return

                ws.message = "已提交密码，等待 muse.ai 会话回跳并提取 Cookie..."
                ws.updated_at = utc_now()
                await self._emit_log(ws.message, level="info", account_email=email, proxy_node=lease.name)
                self._broadcast_state()
                await asyncio.sleep(random.uniform(1.2, 1.8))
            else:
                ws.message = "已提交邮箱，轮询接码接口等待 6 位验证码..."
                ws.updated_at = utc_now()
                await self._emit_log(ws.message, level="info", account_email=email, proxy_node=lease.name)
                self._broadcast_state()
                await asyncio.sleep(random.uniform(1.4, 2.2))

                if self._stop_event.is_set():
                    return

                code = f"{random.randint(100000, 999999)}"
                ws.message = f"收到新验证码 {code}，正在填入并等待会话回跳..."
                ws.updated_at = utc_now()
                await self._emit_log(ws.message, level="info", account_email=email, proxy_node=lease.name)
                self._broadcast_state()
                await asyncio.sleep(random.uniform(1.3, 2.0))

            vm_hex = f"{random.randint(0x10000000, 0xFFFFFFFF):08x}"
            prefix = email.split("@")[0].replace(".", "_")
            cookies = [
                {"name": "hatch_sess", "value": f"demo_hatch_sess_{prefix}_{vm_hex}", "domain": ".muse.ai", "path": "/"},
                {"name": "hatch_vml", "value": f"demo_hatch_vml_{prefix}_{vm_hex}", "domain": ".muse.ai", "path": "/"},
                {"name": "hatch_gw", "value": f"demo_hatch_gw_{prefix}_{vm_hex}", "domain": ".muse.ai", "path": "/"},
                {"name": "__Host-hatch_one_tap", "value": f"demo_one_tap_{prefix}_{vm_hex}", "domain": "muse.ai", "path": "/"},
            ]
            reason = f"提取成功 (hatch_sess, hatch_vml, hatch_gw, __Host-hatch_one_tap) | 复检: 有效 (status=assigned, vm={vm_hex})"
            await self.db.save_account_result(
                account_id,
                AccountStatus.SUCCESS,
                reason=reason,
                cookies=cookies,
                proxy_node=lease.name,
                cookie_valid=1,
            )
            await self.proxy_manager.report_node_success(lease.name)
            await self._emit_log(f"登录成功: {reason}", level="success", account_email=email, proxy_node=lease.name)
            self.event_bus.publish("account_updated", {"id": account_id, "status": AccountStatus.SUCCESS.value})
        finally:
            await self.proxy_manager.release_lease(lease.name)

    async def validate_cookies_batch(
        self,
        account_ids: list[int] | None = None,
        requeue_invalid: bool = False,
    ) -> dict[str, Any]:
        targets = (
            await self.db.get_accounts_by_ids(account_ids)
            if account_ids
            else [a for a in await self.db.list_accounts(limit=5000) if a.get("hatch_sess")]
        )
        if not targets:
            return {"total": 0, "valid": 0, "invalid": 0}

        self._validating = True
        self._broadcast_state()
        valid_cnt = 0
        try:
            await self._emit_log(f"[DEMO] 开始批量复检 {len(targets)} 个账号的 Cookie 有效性...", level="info")
            for acc in targets:
                await asyncio.sleep(0.45)
                msg = "有效 (status=assigned, HTTP 200)"
                await self.db.update_cookie_validation(int(acc["id"]), is_valid=True, reason=msg)
                valid_cnt += 1
                await self._emit_log(f"Cookie 复检: {msg}", level="success", account_email=acc["email"], proxy_node=acc.get("last_proxy_node") or "US-West-01")
            await self._emit_log(f"[DEMO] Cookie 复检完成：有效 {valid_cnt}，失效 0", level="info")
            return {"total": len(targets), "valid": valid_cnt, "invalid": 0}
        finally:
            self._validating = False
            await self._broadcast_update()

    async def start_human_assist(self, account_id: int) -> dict[str, Any]:
        acc = await self.db.get_account(account_id)
        if not acc:
            raise ValueError("账号不存在")

        async def _sim_assist() -> None:
            await self.db.mark_account_running(account_id, "US-West-01")
            self.event_bus.publish("account_updated", {"id": account_id, "status": AccountStatus.RUNNING.value})
            await self._emit_log(f"[DEMO 人工辅助] 已为 {acc['email']} 打开有头窗口等待验证...", level="info", account_email=acc["email"], proxy_node="US-West-01")
            await asyncio.sleep(2.5)
            prefix = acc["email"].split("@")[0].replace(".", "_")
            cookies = [
                {"name": "hatch_sess", "value": f"demo_assist_sess_{prefix}", "domain": ".muse.ai", "path": "/"},
                {"name": "hatch_vml", "value": f"demo_assist_vml_{prefix}", "domain": ".muse.ai", "path": "/"},
            ]
            await self.db.save_account_result(
                account_id,
                AccountStatus.SUCCESS,
                reason="人工辅助登录成功 | 复检: 有效 (status=assigned)",
                cookies=cookies,
                proxy_node="US-West-01",
                cookie_valid=1,
            )
            await self._emit_log("[DEMO 人工辅助] 验证完成，已自动提取并入库 Cookie", level="success", account_email=acc["email"], proxy_node="US-West-01")
            self.event_bus.publish("account_updated", {"id": account_id, "status": AccountStatus.SUCCESS.value})
            await self._broadcast_update()

        self._assist_tasks[account_id] = asyncio.create_task(_sim_assist())
        return {"ok": True, "account_id": account_id}
