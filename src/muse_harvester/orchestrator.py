from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass, field
from typing import Any

from .browser_worker import login_account_auto, login_account_human_assist, validate_cookies_http
from .db import Database, utc_now
from .mail_client import MailClient
from .models import AccountStatus
from .proxy_manager import ProxyManager


@dataclass
class WorkerState:
    worker_id: int
    status: str = "idle"  # idle | working | cooling | waiting_proxy
    email: str = ""
    proxy_node: str = ""
    message: str = ""
    updated_at: str = field(default_factory=utc_now)


class EventBus:
    """In-memory pub/sub for Server-Sent Events (SSE) live console updates."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=200)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(q)

    def publish(self, event_type: str, payload: dict[str, Any]) -> None:
        msg = {"type": event_type, "data": payload}
        for q in list(self._subscribers):
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:
                try:
                    q.get_nowait()
                    q.put_nowait(msg)
                except Exception:
                    pass


class BatchOrchestrator:
    """Coordinates 2~3 concurrent workers, distinct proxy leases, random pacing, and 2-level circuit breaking."""

    def __init__(self, db: Database, proxy_manager: ProxyManager, event_bus: EventBus) -> None:
        self.db = db
        self.proxy_manager = proxy_manager
        self.event_bus = event_bus
        self.mail_client = MailClient(db=db)

        self._run_task: asyncio.Task[None] | None = None
        self._assist_tasks: dict[int, asyncio.Task[None]] = {}
        self._stop_event = asyncio.Event()
        self._pause_event = asyncio.Event()  # set = running, clear = paused
        self._pause_event.set()

        self._workers: dict[int, WorkerState] = {}
        self._state: str = "idle"  # idle | running | paused | circuit_broken | stopping
        self._circuit_reason: str = ""
        self._global_risk_streak: int = 0
        self._queue_remaining: int = 0
        self._total_in_batch: int = 0
        self._completed_in_batch: int = 0
        self._validating: bool = False
        self._state_lock = asyncio.Lock()

    def get_status(self) -> dict[str, Any]:
        return {
            "state": self._state,
            "circuit_reason": self._circuit_reason,
            "global_risk_streak": self._global_risk_streak,
            "queue_remaining": self._queue_remaining,
            "total_in_batch": self._total_in_batch,
            "completed_in_batch": self._completed_in_batch,
            "validating": self._validating,
            "active_assists": list(self._assist_tasks.keys()),
            "workers": [
                {
                    "worker_id": w.worker_id,
                    "status": w.status,
                    "email": w.email,
                    "proxy_node": w.proxy_node,
                    "message": w.message,
                    "updated_at": w.updated_at,
                }
                for w in self._workers.values()
            ],
        }

    async def _emit_log(
        self,
        message: str,
        level: str = "info",
        account_email: str = "",
        proxy_node: str = "",
    ) -> None:
        ev = await self.db.add_event(
            message=message,
            level=level,
            account_email=account_email,
            proxy_node=proxy_node,
        )
        self.event_bus.publish("log", ev)

    def _broadcast_state(self) -> None:
        self.event_bus.publish("status", self.get_status())

    async def _broadcast_update(self) -> None:
        stats = await self.db.get_stats()
        self.event_bus.publish("stats", stats)
        self._broadcast_state()

    async def start_batch(
        self,
        account_ids: list[int] | None = None,
        statuses: list[str] | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        if self._run_task and not self._run_task.done():
            raise RuntimeError("已有批处理任务正在运行中，请先暂停或停止")

        if account_ids:
            accounts = await self.db.get_accounts_by_ids(account_ids)
        else:
            target_statuses = statuses or [AccountStatus.PENDING.value]
            accounts = await self.db.get_accounts_by_statuses(target_statuses, limit=limit)

        if not accounts:
            raise ValueError("没有符合条件的待处理账号")

        # Ensure proxy pool is ready
        if not self.proxy_manager.status_summary["node_count"]:
            await self.proxy_manager.reload()

        self._stop_event.clear()
        self._pause_event.set()
        self._state = "running"
        self._circuit_reason = ""
        self._global_risk_streak = 0
        self._total_in_batch = len(accounts)
        self._completed_in_batch = 0
        self._queue_remaining = len(accounts)

        self._run_task = asyncio.create_task(self._run_batch(accounts))
        await self._emit_log(f"开始批量任务，共 {len(accounts)} 个账号", level="info")
        await self._broadcast_update()
        return self.get_status()

    async def pause(self) -> dict[str, Any]:
        if self._state == "running":
            self._pause_event.clear()
            self._state = "paused"
            await self._emit_log("任务已手动暂停", level="warn")
            self._broadcast_state()
        return self.get_status()

    async def resume(self) -> dict[str, Any]:
        if self._state in ("paused", "circuit_broken"):
            self._global_risk_streak = 0
            self._circuit_reason = ""
            self._state = "running"
            self._pause_event.set()
            await self._emit_log("任务已恢复继续运行（风控连续计数已清零）", level="info")
            self._broadcast_state()
        return self.get_status()

    async def stop(self) -> dict[str, Any]:
        if self._run_task and not self._run_task.done():
            self._state = "stopping"
            self._stop_event.set()
            self._pause_event.set()
            await self._emit_log("正在停止批量任务...", level="warn")
            self._broadcast_state()
        return self.get_status()

    async def _run_batch(self, accounts: list[dict[str, Any]]) -> None:
        settings = await self.db.get_settings()
        concurrency = max(1, min(int(settings.get("concurrency", 2)), 5))
        if self.proxy_manager.status_summary["mode"] == "fixed":
            concurrency = 1

        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        for acc in accounts:
            queue.put_nowait(acc)

        self._workers = {i: WorkerState(worker_id=i) for i in range(1, concurrency + 1)}
        self._broadcast_state()

        tasks = [
            asyncio.create_task(self._worker_loop(i, queue))
            for i in range(1, concurrency + 1)
        ]
        try:
            await asyncio.gather(*tasks)
        finally:
            self._workers.clear()
            self._state = "idle"
            self._queue_remaining = 0
            await self._emit_log(
                f"批量任务结束：已处理 {self._completed_in_batch}/{self._total_in_batch}",
                level="info",
            )
            await self._broadcast_update()

    async def _worker_loop(self, worker_id: int, queue: asyncio.Queue[dict[str, Any]]) -> None:
        # Stagger concurrent workers slightly on startup to avoid synchronized bursts
        if worker_id > 1:
            await asyncio.sleep((worker_id - 1) * random.uniform(3.0, 6.0))

        while not self._stop_event.is_set():
            await self._pause_event.wait()
            if self._stop_event.is_set():
                break

            try:
                acc = queue.get_nowait()
            except asyncio.QueueEmpty:
                self._workers[worker_id].status = "idle"
                self._workers[worker_id].message = "队列已空"
                self._broadcast_state()
                break

            self._queue_remaining = queue.qsize()
            settings = await self.db.get_settings()
            await self._process_single_account(worker_id, acc, settings)
            queue.task_done()

            self._completed_in_batch += 1
            await self._broadcast_update()

            if self._stop_event.is_set() or queue.empty():
                continue

            # Random cooldown delay between accounts on this worker
            delay_min = max(0, int(settings.get("delay_min_sec", 20)))
            delay_max = max(delay_min, int(settings.get("delay_max_sec", 60)))
            wait_s = random.randint(delay_min, delay_max)
            if wait_s > 0:
                ws = self._workers[worker_id]
                ws.status = "cooling"
                ws.email = ""
                ws.proxy_node = ""
                ws.message = f"防风控随机冷却 {wait_s}s..."
                ws.updated_at = utc_now()
                self._broadcast_state()
                for _ in range(wait_s):
                    if self._stop_event.is_set():
                        break
                    await asyncio.sleep(1)

    async def _process_single_account(
        self,
        worker_id: int,
        acc: dict[str, Any],
        settings: dict[str, Any],
    ) -> None:
        ws = self._workers[worker_id]
        email = acc["email"]
        account_id = int(acc["id"])
        proxy_retry_max = max(0, int(settings.get("proxy_retry_max", 2)))
        global_threshold = max(1, int(settings.get("global_risk_threshold", 4)))

        tried_nodes: set[str] = set()
        attempt = 0

        while True:
            if self._stop_event.is_set():
                return

            ws.status = "waiting_proxy"
            ws.email = email
            ws.message = "等待空闲代理节点..."
            ws.updated_at = utc_now()
            self._broadcast_state()

            lease = None
            for _ in range(30):
                if self._stop_event.is_set():
                    return
                lease = await self.proxy_manager.acquire_lease(exclude_names=tried_nodes)
                if lease:
                    break
                await asyncio.sleep(1.5)

            if not lease:
                await self.db.save_account_result(
                    account_id,
                    AccountStatus.PROXY_ERROR,
                    reason="无可用空闲代理节点（可能全部处于冷却或已禁用）",
                )
                await self._emit_log("无可用代理节点，跳过", level="error", account_email=email)
                return

            tried_nodes.add(lease.name)
            ws.status = "working"
            ws.proxy_node = lease.name
            ws.message = f"登录中 (第 {attempt + 1} 次尝试)"
            ws.updated_at = utc_now()
            await self.db.mark_account_running(account_id, lease.name)
            self._broadcast_state()

            node_name = lease.name

            async def _worker_log(level: str, msg: str, _node: str = node_name) -> None:
                ws.message = msg
                ws.updated_at = utc_now()
                await self._emit_log(msg, level=level, account_email=email, proxy_node=_node)
                self._broadcast_state()

            try:
                result = await login_account_auto(
                    account=acc,
                    lease=lease,
                    settings=settings,
                    mail_client=self.mail_client,
                    cancel_event=self._stop_event,
                    log=_worker_log,
                )
            finally:
                await self.proxy_manager.release_lease(lease.name)

            # Retry proxy/network errors on another node automatically
            if result.status == AccountStatus.PROXY_ERROR and attempt < proxy_retry_max and not self._stop_event.is_set():
                attempt += 1
                await self._emit_log(
                    f"代理异常，切换其他节点重试 ({attempt}/{proxy_retry_max}): {result.reason}",
                    level="warn",
                    account_email=email,
                    proxy_node=lease.name,
                )
                continue

            await self.db.save_account_result(
                account_id=account_id,
                status=result.status,
                reason=result.reason,
                cookies=result.cookies,
                screenshot_path=result.screenshot_path,
                proxy_node=lease.name,
                cookie_valid=result.cookie_valid,
            )
            self.event_bus.publish("account_updated", {"id": account_id, "status": result.status.value})

            if result.status == AccountStatus.SUCCESS:
                await self.proxy_manager.report_node_success(lease.name)
                async with self._state_lock:
                    self._global_risk_streak = 0
                await self._emit_log(
                    f"登录成功: {result.reason}",
                    level="success",
                    account_email=email,
                    proxy_node=lease.name,
                )
            elif result.is_risk_event:
                cooled = await self.proxy_manager.report_node_risk(lease.name, result.reason)
                if cooled:
                    await self._emit_log(
                        f"节点 [{lease.name}] 连续风控已自动进入冷却期",
                        level="warn",
                        proxy_node=lease.name,
                    )
                async with self._state_lock:
                    self._global_risk_streak += 1
                    streak = self._global_risk_streak
                    if streak >= global_threshold and self._state == "running":
                        self._state = "circuit_broken"
                        self._circuit_reason = f"全局跨节点连续触发 {streak} 次风控/验证，已自动熔断暂停！"
                        self._pause_event.clear()
                        await self._emit_log(self._circuit_reason, level="error")
                await self._emit_log(
                    f"触发风控跳过 [{result.status.value}]: {result.reason}",
                    level="warn",
                    account_email=email,
                    proxy_node=lease.name,
                )
            else:
                await self._emit_log(
                    f"标记跳过 [{result.status.value}]: {result.reason}",
                    level="warn",
                    account_email=email,
                    proxy_node=lease.name,
                )
            return

    async def start_human_assist(self, account_id: int) -> dict[str, Any]:
        if account_id in self._assist_tasks and not self._assist_tasks[account_id].done():
            raise RuntimeError("该账号已在人工辅助登录中")
        acc = await self.db.get_account(account_id)
        if not acc:
            raise ValueError("账号不存在")

        if not self.proxy_manager.status_summary["node_count"]:
            await self.proxy_manager.reload()

        async def _runner() -> None:
            lease = await self.proxy_manager.acquire_lease()
            if not lease:
                await self._emit_log("无可用代理节点启动人工辅助", level="error", account_email=acc["email"])
                return
            await self.db.mark_account_running(account_id, lease.name)
            self.event_bus.publish("account_updated", {"id": account_id, "status": AccountStatus.RUNNING.value})
            self._broadcast_state()

            async def _log(level: str, msg: str) -> None:
                await self._emit_log(msg, level=level, account_email=acc["email"], proxy_node=lease.name)

            try:
                settings = await self.db.get_settings()
                res = await login_account_human_assist(acc, lease, settings, self.mail_client, log=_log)
                await self.db.save_account_result(
                    account_id=account_id,
                    status=res.status,
                    reason=res.reason,
                    cookies=res.cookies,
                    screenshot_path=res.screenshot_path,
                    proxy_node=lease.name,
                    cookie_valid=res.cookie_valid,
                )
                await self._emit_log(
                    f"[人工辅助结束] {res.status.value}: {res.reason}",
                    level="success" if res.status == AccountStatus.SUCCESS else "warn",
                    account_email=acc["email"],
                    proxy_node=lease.name,
                )
            finally:
                await self.proxy_manager.release_lease(lease.name)
                self._assist_tasks.pop(account_id, None)
                self.event_bus.publish("account_updated", {"id": account_id})
                await self._broadcast_update()

        self._assist_tasks[account_id] = asyncio.create_task(_runner())
        self._broadcast_state()
        return {"ok": True, "account_id": account_id}

    async def validate_cookies_batch(
        self,
        account_ids: list[int] | None = None,
        requeue_invalid: bool = False,
    ) -> dict[str, Any]:
        if self._validating:
            raise RuntimeError("已有 Cookie 复检任务在运行")

        if account_ids:
            targets = await self.db.get_accounts_by_ids(account_ids)
        else:
            targets = [a for a in await self.db.list_accounts(limit=5000) if a.get("hatch_sess")]

        if not targets:
            return {"total": 0, "valid": 0, "invalid": 0}

        if not self.proxy_manager.status_summary["node_count"]:
            await self.proxy_manager.reload()

        self._validating = True
        self._broadcast_state()
        valid_cnt = 0
        invalid_cnt = 0
        sem = asyncio.Semaphore(3)

        async def _check_one(acc: dict[str, Any]) -> None:
            nonlocal valid_cnt, invalid_cnt
            async with sem:
                lease = await self.proxy_manager.acquire_lease()
                if not lease:
                    return
                try:
                    ok, msg = await validate_cookies_http(
                        acc.get("cookies_json", ""),
                        acc.get("cookie_header", ""),
                        lease.proxy_url,
                    )
                    await self.db.update_cookie_validation(
                        int(acc["id"]),
                        is_valid=ok,
                        reason=msg,
                        requeue_if_invalid=requeue_invalid,
                    )
                    if ok:
                        valid_cnt += 1
                    else:
                        invalid_cnt += 1
                    await self._emit_log(
                        f"Cookie 复检: {msg}",
                        level="success" if ok else "warn",
                        account_email=acc["email"],
                        proxy_node=lease.name,
                    )
                finally:
                    await self.proxy_manager.release_lease(lease.name)

        try:
            await self._emit_log(f"开始批量复检 {len(targets)} 个账号的 Cookie 有效性...", level="info")
            await asyncio.gather(*(_check_one(a) for a in targets))
            await self._emit_log(
                f"Cookie 复检完成：有效 {valid_cnt}，失效 {invalid_cnt}"
                + ("（失效号已自动回队列）" if requeue_invalid else ""),
                level="info",
            )
            return {"total": len(targets), "valid": valid_cnt, "invalid": invalid_cnt}
        finally:
            self._validating = False
            await self._broadcast_update()
