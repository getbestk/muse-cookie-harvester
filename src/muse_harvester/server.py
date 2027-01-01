from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .config import SCREENSHOTS_DIR, UPLOADED_CLASH_YAML, ensure_dirs
from .db import Database
from .demo import DEMO_DB_PATH, DemoBatchOrchestrator, DemoProxyManager, seed_demo_database
from .download_mihomo import download_mihomo
from .exporter import (
    export_cookie_header_txt,
    export_failed_txt,
    export_full_json,
    export_muse2api_batch_txt,
    push_accounts_to_muse2api,
)
from .models import (
    AccountStatus,
    ImportRequest,
    MailTestRequest,
    ProxyToggleRequest,
    PushMuse2ApiRequest,
    RetryRequest,
    SettingsUpdateRequest,
    StartBatchRequest,
    ValidateCookiesRequest,
)
from .orchestrator import BatchOrchestrator, EventBus
from .parser import parse_accounts_text
from .proxy_manager import ProxyManager, parse_clash_proxies

STATIC_DIR = Path(__file__).resolve().parent / "static"

DEMO_MODE = os.environ.get("MUSE_HARVESTER_DEMO", "").strip().lower() in ("1", "true", "yes")

db = Database(DEMO_DB_PATH if DEMO_MODE else None) if DEMO_MODE else Database()
event_bus = EventBus()
proxy_manager: ProxyManager = DemoProxyManager(db) if DEMO_MODE else ProxyManager(db)
orchestrator: BatchOrchestrator = (
    DemoBatchOrchestrator(db, proxy_manager, event_bus)
    if DEMO_MODE
    else BatchOrchestrator(db, proxy_manager, event_bus)
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_dirs()
    if DEMO_MODE and DEMO_DB_PATH.exists():
        DEMO_DB_PATH.unlink(missing_ok=True)
    await db.init()
    if DEMO_MODE:
        await seed_demo_database(db)
    await proxy_manager.reload()
    yield
    await orchestrator.stop()
    await proxy_manager.stop()
    await db.close()


app = FastAPI(title="Muse Harvester", lifespan=lifespan)


@app.middleware("http")
async def _no_cache_ui_middleware(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return response


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/overview")
async def get_overview() -> dict[str, Any]:
    return {
        "demo_mode": DEMO_MODE,
        "stats": await db.get_stats(),
        "orchestrator": orchestrator.get_status(),
        "proxy_summary": proxy_manager.status_summary,
        "events": await db.list_events(limit=80),
        "settings": await db.get_settings(),
    }


@app.get("/api/events/stream")
async def stream_events() -> StreamingResponse:
    queue = event_bus.subscribe()

    async def _gen():
        try:
            yield f"data: {json.dumps({'type': 'hello', 'data': orchestrator.get_status()}, ensure_ascii=False)}\n\n"
            while True:
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {json.dumps(msg, ensure_ascii=False)}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            event_bus.unsubscribe(queue)

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------- Accounts ----------


def _credential_type(acc: dict[str, Any]) -> str:
    has_pwd = bool(str(acc.get("password") or "").strip())
    has_mail = bool(str(acc.get("mail_url") or "").strip())
    if has_pwd and has_mail:
        return "hybrid"
    if has_pwd:
        return "password"
    if has_mail:
        return "mail"
    return "none"


@app.get("/api/accounts")
async def list_accounts(
    status: str = Query("all"),
    search: str = Query(""),
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    rows = await db.list_accounts(status=status, search=search.strip() or None, limit=limit, offset=offset)
    # Strip raw cookies and plaintext passwords from list payload for performance & privacy
    slim: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["has_cookies"] = bool(item.get("hatch_sess"))
        item["hatch_sess_preview"] = (item["hatch_sess"][:24] + "...") if item.get("hatch_sess") else ""
        item["has_password"] = bool(str(item.get("password") or "").strip())
        item["has_mail_url"] = bool(str(item.get("mail_url") or "").strip())
        item["credential_type"] = _credential_type(item)
        item.pop("password", None)
        item.pop("cookies_json", None)
        item.pop("cookie_header", None)
        slim.append(item)
    return {"items": slim, "stats": await db.get_stats()}


@app.get("/api/accounts/{account_id}/detail")
async def get_account_detail(account_id: int) -> dict[str, Any]:
    acc = await db.get_account(account_id)
    if not acc:
        raise HTTPException(status_code=404, detail="账号不存在")
    return {
        "id": acc["id"],
        "email": acc["email"],
        "status": acc["status"],
        "reason": acc["reason"],
        "source_file": acc["source_file"],
        "mail_url": acc["mail_url"],
        "password": acc.get("password", ""),
        "has_password": bool(str(acc.get("password") or "").strip()),
        "has_mail_url": bool(str(acc.get("mail_url") or "").strip()),
        "credential_type": _credential_type(acc),
        "cookie_valid": acc["cookie_valid"],
        "hatch_sess": acc["hatch_sess"],
        "cookie_header": acc["cookie_header"],
        "cookies_json": acc["cookies_json"],
        "last_proxy_node": acc["last_proxy_node"],
        "screenshot_path": acc["screenshot_path"],
        "updated_at": acc["updated_at"],
    }


@app.get("/api/accounts/{account_id}/cookie")
async def get_account_cookie(account_id: int) -> dict[str, Any]:
    acc = await db.get_account(account_id)
    if not acc:
        raise HTTPException(status_code=404, detail="账号不存在")
    return {
        "id": acc["id"],
        "email": acc["email"],
        "status": acc["status"],
        "cookie_valid": acc["cookie_valid"],
        "hatch_sess": acc["hatch_sess"],
        "cookie_header": acc["cookie_header"],
        "cookies_json": acc["cookies_json"],
    }


@app.post("/api/accounts/import")
async def import_text(req: ImportRequest) -> dict[str, Any]:
    parsed, skipped = parse_accounts_text(req.text, source_file=req.source_name)
    res = await db.import_accounts(parsed, import_existing_cookies=req.import_existing_cookies)
    await db.add_event(
        f"导入 {req.source_name}: 新增 {res['inserted']}，更新凭证 {res['updated']}，重复 {res['duplicates']}，忽略无效行 {skipped}",
        level="info",
    )
    event_bus.publish("stats", await db.get_stats())
    return {**res, "parsed": len(parsed), "skipped_lines": skipped}


@app.post("/api/accounts/upload")
async def upload_files(
    files: list[UploadFile] = File(...),
    import_existing_cookies: bool = Form(False),
) -> dict[str, Any]:
    total_inserted = 0
    total_updated = 0
    total_dups = 0
    total_skipped = 0
    file_results: list[dict[str, Any]] = []

    for f in files:
        raw = await f.read()
        text = raw.decode("utf-8", errors="replace")
        fname = f.filename or "uploaded.txt"
        parsed, skipped = parse_accounts_text(text, source_file=fname)
        res = await db.import_accounts(parsed, import_existing_cookies=import_existing_cookies)
        total_inserted += res["inserted"]
        total_updated += res["updated"]
        total_dups += res["duplicates"]
        total_skipped += skipped
        file_results.append({"file": fname, "parsed": len(parsed), **res, "skipped_lines": skipped})

    await db.add_event(
        f"批量上传 {len(files)} 个文件: 新增 {total_inserted}，更新凭证 {total_updated}，重复 {total_dups}，忽略无效行 {total_skipped}",
        level="info",
    )
    event_bus.publish("stats", await db.get_stats())
    return {
        "inserted": total_inserted,
        "updated": total_updated,
        "duplicates": total_dups,
        "skipped_lines": total_skipped,
        "files": file_results,
    }


@app.post("/api/accounts/retry")
async def retry_accounts(req: RetryRequest) -> dict[str, Any]:
    statuses = [s.value for s in req.statuses] if req.statuses else None
    count = await db.reset_accounts_to_pending(account_ids=req.account_ids, statuses=statuses)
    await db.add_event(f"已将 {count} 个账号重置为待处理状态", level="info")
    event_bus.publish("stats", await db.get_stats())
    return {"reset_count": count}


@app.post("/api/accounts/delete")
async def delete_accounts(req: RetryRequest) -> dict[str, Any]:
    if not req.account_ids:
        return {"deleted": 0}
    count = await db.delete_accounts(req.account_ids)
    event_bus.publish("stats", await db.get_stats())
    return {"deleted": count}


@app.post("/api/accounts/{account_id}/assist")
async def assist_account(account_id: int) -> dict[str, Any]:
    try:
        return await orchestrator.start_human_assist(account_id)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/screenshots/{filename}")
async def get_screenshot(filename: str) -> FileResponse:
    safe_name = Path(filename).name
    target = SCREENSHOTS_DIR / safe_name
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="截图不存在")
    return FileResponse(target, media_type="image/png")


# ---------- Batch Control ----------


@app.post("/api/batch/start")
async def batch_start(req: StartBatchRequest) -> dict[str, Any]:
    try:
        return await orchestrator.start_batch(
            account_ids=req.account_ids,
            statuses=[s.value for s in req.statuses],
            limit=req.limit,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/batch/pause")
async def batch_pause() -> dict[str, Any]:
    return await orchestrator.pause()


@app.post("/api/batch/resume")
async def batch_resume() -> dict[str, Any]:
    return await orchestrator.resume()


@app.post("/api/batch/stop")
async def batch_stop() -> dict[str, Any]:
    return await orchestrator.stop()


# ---------- Cookie Validation ----------


@app.post("/api/cookies/validate")
async def validate_cookies(req: ValidateCookiesRequest) -> dict[str, Any]:
    try:
        return await orchestrator.validate_cookies_batch(
            account_ids=req.account_ids,
            requeue_invalid=req.requeue_invalid,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------- Export & muse2api Push ----------


def _is_exportable_valid(acc: dict[str, Any]) -> bool:
    return (
        acc.get("status") == AccountStatus.SUCCESS.value
        and acc.get("cookie_valid") == 1
        and bool(acc.get("hatch_sess"))
    )


def _parse_ids_param(ids: str) -> list[int]:
    result: list[int] = []
    for part in (ids or "").split(","):
        s = part.strip()
        if not s:
            continue
        if s.isdigit():
            result.append(int(s))
    return result


@app.get("/api/export/{fmt}")
async def export_data(
    fmt: str,
    status: str = Query("all"),
    ids: str = Query(""),
    valid_only: bool = Query(True),
) -> PlainTextResponse:
    selected_ids = _parse_ids_param(ids)
    if selected_ids:
        rows = await db.get_accounts_by_ids(selected_ids)
        if status and status != "all":
            rows = [r for r in rows if r.get("status") == status]
    else:
        rows = await db.list_accounts(status=status if status != "all" else None, limit=5000)

    suffix = "_selected" if selected_ids else ""

    if fmt == "muse2api_txt":
        targets = [r for r in rows if _is_exportable_valid(r)] if valid_only else [r for r in rows if r.get("hatch_sess")]
        content = export_muse2api_batch_txt(targets)
        return PlainTextResponse(
            content,
            headers={"Content-Disposition": f'attachment; filename="muse2api_accounts{suffix}.txt"'},
        )
    if fmt == "cookie_header_txt":
        targets = [r for r in rows if _is_exportable_valid(r)] if valid_only else [r for r in rows if r.get("hatch_sess")]
        content = export_cookie_header_txt(targets)
        return PlainTextResponse(
            content,
            headers={"Content-Disposition": f'attachment; filename="muse_cookies_header{suffix}.txt"'},
        )
    if fmt == "json":
        targets = [r for r in rows if _is_exportable_valid(r)] if valid_only else [r for r in rows if r.get("hatch_sess")]
        content = export_full_json(targets)
        return PlainTextResponse(
            content,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="muse_cookies_full{suffix}.json"'},
        )
    if fmt == "failed_txt":
        content = export_failed_txt(rows)
        return PlainTextResponse(
            content,
            headers={"Content-Disposition": f'attachment; filename="muse_failed_accounts{suffix}.txt"'},
        )
    raise HTTPException(status_code=400, detail=f"不支持的导出格式: {fmt}")


@app.post("/api/export/push-muse2api")
async def push_muse2api(req: PushMuse2ApiRequest) -> dict[str, Any]:
    settings = await db.get_settings()
    gateway_url = (req.gateway_url or settings.get("muse2api_url") or "").strip()
    admin_key = (req.admin_key if req.admin_key is not None else settings.get("muse2api_admin_key") or "").strip()
    if not gateway_url:
        raise HTTPException(status_code=400, detail="请先在设置或弹窗中填写 muse2api 地址")

    if req.account_ids:
        targets = await db.get_accounts_by_ids(req.account_ids)
    else:
        targets = await db.get_accounts_by_statuses([AccountStatus.SUCCESS.value])

    if req.valid_only:
        targets = [t for t in targets if _is_exportable_valid(t)]
    else:
        targets = [t for t in targets if t.get("hatch_sess")]

    if not targets:
        msg = (
            "没有可推送的成功且 Cookie 有效账号（请先复检 Cookie 或取消「仅成功且有效」限制）"
            if req.valid_only
            else "没有可推送的已提取 Cookie 账号"
        )
        raise HTTPException(status_code=400, detail=msg)

    if DEMO_MODE:
        result = {
            "total": len(targets),
            "succeeded": len(targets),
            "failed": 0,
            "mode": "demo",
            "details": [{"email": t["email"], "ok": True, "status": 200} for t in targets],
        }
        await db.add_event(
            f"[DEMO] 模拟推送 muse2api 完成: 成功 {result['succeeded']}/{result['total']}",
            level="success",
        )
        return result

    result = await push_accounts_to_muse2api(targets, gateway_url=gateway_url, admin_key=admin_key)
    await db.add_event(
        f"推送 muse2api 完成: 成功 {result['succeeded']}/{result['total']}，失败 {result['failed']}",
        level="success" if result["failed"] == 0 else "warn",
    )
    return result


# ---------- Proxies ----------


@app.get("/api/proxies")
async def get_proxies() -> dict[str, Any]:
    return {
        "summary": proxy_manager.status_summary,
        "nodes": await db.list_proxy_nodes(),
    }


@app.post("/api/proxies/reload")
async def reload_proxies() -> dict[str, Any]:
    summary = await proxy_manager.reload()
    await db.add_event(
        f"代理池重载完成 ({summary['mode']}): 共 {summary['node_count']} 个节点，sidecar={'运行中' if summary['sidecar_running'] else '未运行'}",
        level="info" if not summary["sidecar_error"] else "error",
    )
    return {"summary": summary, "nodes": await db.list_proxy_nodes()}


@app.post("/api/proxies/upload-yaml")
async def upload_clash_yaml(file: UploadFile = File(...)) -> dict[str, Any]:
    raw = await file.read()
    ensure_dirs()
    tmp_path = UPLOADED_CLASH_YAML.with_suffix(".tmp.yaml")
    tmp_path.write_bytes(raw)
    try:
        proxies = parse_clash_proxies(tmp_path)
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"YAML 解析失败: {exc}") from exc
    if not proxies:
        tmp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="未在上传的 YAML 中找到有效代理节点 (proxies)")

    tmp_path.replace(UPLOADED_CLASH_YAML)
    await db.update_settings(
        {
            "proxy_mode": "flclash_mihomo",
            "flclash_profile_path": str(UPLOADED_CLASH_YAML),
        }
    )
    summary = await proxy_manager.reload()
    await db.add_event(
        f"已上传 Clash 订阅 {file.filename or 'profile.yaml'}，解析 {len(proxies)} 个节点",
        level="success" if not summary["sidecar_error"] else "warn",
    )
    return {"parsed_nodes": len(proxies), "summary": summary, "nodes": await db.list_proxy_nodes()}


@app.post("/api/proxies/download-mihomo")
async def api_download_mihomo() -> dict[str, Any]:
    try:
        res = await download_mihomo(target_path=proxy_manager.mihomo_bin)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"下载 mihomo 失败: {exc}") from exc
    summary = await proxy_manager.reload()
    await db.add_event(
        f"已下载 mihomo {res['version']} ({res['asset']})",
        level="success",
    )
    return {**res, "summary": summary, "nodes": await db.list_proxy_nodes()}


@app.post("/api/proxies/test-all")
async def test_all_proxies(only_enabled: bool = Query(False)) -> dict[str, Any]:
    results = await proxy_manager.test_all_nodes(only_enabled=only_enabled)
    ok_cnt = sum(1 for r in results if r.get("ok"))
    await db.add_event(f"代理延迟测速完成: {ok_cnt}/{len(results)} 节点可连通 muse.ai", level="info")
    return {"results": results, "nodes": await db.list_proxy_nodes()}


@app.post("/api/proxies/{name}/test")
async def test_single_proxy(name: str) -> dict[str, Any]:
    return await proxy_manager.test_node_latency(name)


@app.post("/api/proxies/{name}/toggle")
async def toggle_proxy(name: str, req: ProxyToggleRequest) -> dict[str, Any]:
    await db.set_proxy_node_enabled(name, req.enabled)
    return {"ok": True, "name": name, "enabled": req.enabled}


# ---------- Mail Resolver Tester & Learned Rules ----------


@app.post("/api/mail/test")
async def test_mail_url(req: MailTestRequest) -> dict[str, Any]:
    mail_url = req.mail_url.strip()
    if not mail_url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="请填写有效的 http(s):// 接码链接")

    if DEMO_MODE:
        return {
            "ok": True,
            "resolved_via": "l1_http",
            "code": "839204",
            "subject": "Use code 839204 to log in",
            "sender": "notification@email.meta.com",
            "timestamp": "2027-01-01 12:00:00",
            "is_empty": False,
            "is_suspended_notice": False,
            "is_invalid_mailbox": False,
            "invalid_reason": "",
            "is_gated": False,
            "gate_reason": "",
            "learned_template": "",
            "body_preview": "[DEMO] Use code 839204 to log in",
            "rules": await db.list_mail_rules(),
        }

    settings = await db.get_settings()
    channel = str(settings.get("browser_channel") or "chrome")
    lease = None
    proxy_url: str | None = None
    if req.use_proxy_fallback and proxy_manager.status_summary["node_count"]:
        lease = await proxy_manager.acquire_lease()
        if lease:
            proxy_url = lease.proxy_url

    try:
        snap = await orchestrator.mail_client.fetch_snapshot(
            mail_url,
            email=req.email.strip(),
            proxy_url=proxy_url,
            allow_browser=req.allow_browser,
            browser_channel=channel,
        )
        return {
            "ok": not snap.is_gated and not snap.is_invalid_mailbox,
            "resolved_via": snap.resolved_via,
            "code": snap.code,
            "subject": snap.subject,
            "sender": snap.sender,
            "timestamp": snap.timestamp,
            "is_empty": snap.is_empty,
            "is_suspended_notice": snap.is_suspended_notice,
            "is_invalid_mailbox": snap.is_invalid_mailbox,
            "invalid_reason": snap.invalid_reason,
            "is_gated": snap.is_gated,
            "gate_reason": snap.gate_reason,
            "learned_template": snap.learned_template,
            "body_preview": (snap.body_text or "")[:360],
            "rules": await db.list_mail_rules(),
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"接码测试失败: {str(exc)[:220]}") from exc
    finally:
        if lease is not None:
            await proxy_manager.release_lease(lease.name)


@app.get("/api/mail/rules")
async def list_mail_rules() -> dict[str, Any]:
    return {"items": await db.list_mail_rules()}


@app.delete("/api/mail/rules/{host}")
async def delete_mail_rule(host: str) -> dict[str, Any]:
    deleted = await db.delete_mail_rule(host)
    orchestrator.mail_client._memory_rules.pop(host.strip().lower(), None)
    return {"deleted": deleted, "items": await db.list_mail_rules()}


@app.delete("/api/mail/rules")
async def clear_mail_rules() -> dict[str, Any]:
    deleted = await db.clear_mail_rules()
    orchestrator.mail_client._memory_rules.clear()
    return {"deleted": deleted, "items": []}


# ---------- Settings ----------


@app.get("/api/settings")
async def get_settings() -> dict[str, Any]:
    return await db.get_settings()


@app.put("/api/settings")
async def update_settings(req: SettingsUpdateRequest) -> dict[str, Any]:
    old = await db.get_settings()
    updated = await db.update_settings(req.settings)
    proxy_keys = {"proxy_mode", "flclash_profile_path", "fixed_proxy_url", "custom_proxies_text", "mihomo_base_port", "exclude_hk_nodes"}
    if any(old.get(k) != updated.get(k) for k in proxy_keys):
        await proxy_manager.reload()
    return updated
