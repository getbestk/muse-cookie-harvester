from __future__ import annotations

import asyncio
import atexit
import os
import re
import socket
import stat
import subprocess
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import yaml

from .config import (
    MIHOMO_BINARY,
    MIHOMO_DIR,
    UPLOADED_CLASH_YAML,
    ensure_dirs,
    get_default_clash_profile_dirs,
)
from .db import Database

INFO_NODE_KEYWORDS = (
    "剩余流量",
    "距离下次重置",
    "套餐到期",
    "过期",
    "官网",
    "到期",
    "流量",
    "reset",
    "expire",
    "traffic",
    "direct",
    "reject",
)

HK_KEYWORDS = ("hk", "香港", "hong kong", "hongkong", "🇭🇰")

REGION_PROFILES: list[tuple[tuple[str, ...], str, str, str]] = [
    (("usa", "us-", "美国", "🇺🇸", "united states"), "US", "America/Los_Angeles", "en-US"),
    (("japan", "jp", "日本", "🇯🇵"), "JP", "Asia/Tokyo", "en-US"),
    (("singapore", "sg", "新加坡", "🇸🇬"), "SG", "Asia/Singapore", "en-US"),
    (("korea", "kr", "韩国", "🇰🇷"), "KR", "Asia/Seoul", "en-US"),
    (("germany", "de", "德国", "🇩🇪"), "DE", "Europe/Berlin", "en-US"),
    (("france", "fr", "法国", "🇫🇷"), "FR", "Europe/Paris", "en-US"),
    (("britan", "britain", "uk", "gb", "英国", "🇬🇧"), "GB", "Europe/London", "en-GB"),
    (("tw", "台湾", "taiwan", "🇹🇼"), "TW", "Asia/Taipei", "en-US"),
    (("hk", "香港", "hong kong", "🇭🇰"), "HK", "Asia/Hong_Kong", "en-US"),
    (("canada", "ca", "加拿大", "🇨🇦"), "CA", "America/Toronto", "en-US"),
    (("australia", "au", "澳洲", "澳大利亚", "🇦🇺"), "AU", "Australia/Sydney", "en-AU"),
]


def detect_region(name: str) -> tuple[str, str, str]:
    """Return `(region_code, timezone_id, locale)` for a proxy node name."""
    low = name.lower()
    for keys, code, tz, loc in REGION_PROFILES:
        if any(k in low for k in keys):
            return code, tz, loc
    return "OTHER", "America/Los_Angeles", "en-US"


def is_info_node(name: str) -> bool:
    low = name.lower()
    return any(k in low for k in INFO_NODE_KEYWORDS)


def is_hk_node(name: str) -> bool:
    low = name.lower()
    return any(k in low for k in HK_KEYWORDS)


def discover_clash_profile_path(
    profile_dirs: list[Path] | None = None,
    uploaded_path: Path = UPLOADED_CLASH_YAML,
) -> Path | None:
    """Locate a Clash/Mihomo profile YAML: uploaded file first, then common client directories."""
    try:
        if uploaded_path.exists() and uploaded_path.is_file():
            return uploaded_path
    except OSError:
        pass

    dirs = profile_dirs if profile_dirs is not None else get_default_clash_profile_dirs()
    candidates: list[Path] = []
    for d in dirs:
        try:
            if not d.exists() or not d.is_dir():
                continue
            for p in d.glob("*.y*ml"):
                if p.is_file() and p.stat().st_size > 200:
                    candidates.append(p)
        except OSError:
            continue

    # Prefer the largest valid subscription YAML (typically the full multi-node subscription)
    candidates.sort(key=lambda p: p.stat().st_size, reverse=True)
    for c in candidates:
        try:
            if parse_clash_proxies(c):
                return c
        except Exception:
            continue
    return None


def parse_clash_proxies(yaml_path: Path) -> list[dict[str, Any]]:
    """Extract valid proxy dicts from a Clash/Mihomo YAML profile."""
    raw = yaml.safe_load(yaml_path.read_text(encoding="utf-8", errors="replace"))
    if not isinstance(raw, dict):
        return []
    proxies = raw.get("proxies") or []
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for p in proxies:
        if not isinstance(p, dict):
            continue
        name = str(p.get("name") or "").strip()
        ptype = str(p.get("type") or "").strip().lower()
        if not name or not ptype or name in seen:
            continue
        if is_info_node(name):
            continue
        if ptype in ("select", "url-test", "fallback", "load-balance", "direct", "reject"):
            continue
        seen.add(name)
        result.append(p)
    return result


def parse_custom_proxy_line(line: str) -> str | None:
    """Normalize `ip:port`, `ip:port:user:pass`, or full `http(s)/socks5://...` into a proxy URL."""
    s = line.strip()
    if not s or s.startswith("#"):
        return None
    if re.match(r"^(https?|socks5h?)://", s, re.I):
        return s
    parts = s.split(":")
    if len(parts) == 2 and parts[1].isdigit():
        return f"http://{parts[0]}:{parts[1]}"
    if len(parts) == 4 and parts[1].isdigit():
        return f"http://{parts[2]}:{parts[3]}@{parts[0]}:{parts[1]}"
    return None


@dataclass
class ProxyLease:
    name: str
    proxy_url: str
    region: str
    timezone_id: str
    locale: str
    local_port: int = 0


class ProxyManager:
    """Manages multi-node Mihomo sidecar, fixed/custom proxy modes, exclusive leases, and cooldowns."""

    def __init__(self, db: Database, mihomo_bin: Path = MIHOMO_BINARY) -> None:
        self.db = db
        self.mihomo_bin = mihomo_bin
        self._proc: subprocess.Popen[bytes] | None = None
        self._lock = asyncio.Lock()
        self._in_use: set[str] = set()
        self._rr_index = 0
        self._nodes_by_name: dict[str, dict[str, Any]] = {}
        self._custom_urls: dict[str, str] = {}
        self._mode: str = "flclash_mihomo"
        self._active_profile_path: str = ""
        self._sidecar_error: str = ""
        atexit.register(self.stop_sync)

    @property
    def sidecar_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def status_summary(self) -> dict[str, Any]:
        return {
            "mode": self._mode,
            "sidecar_running": self.sidecar_running,
            "mihomo_binary_exists": self.mihomo_bin.exists(),
            "active_profile_path": self._active_profile_path,
            "node_count": len(self._nodes_by_name),
            "in_use_nodes": sorted(self._in_use),
            "sidecar_error": self._sidecar_error,
        }

    def stop_sync(self) -> None:
        if self._proc is not None:
            try:
                if self._proc.poll() is None:
                    self._proc.terminate()
                    try:
                        self._proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        self._proc.kill()
            except Exception:
                pass
            self._proc = None

    async def stop(self) -> None:
        self.stop_sync()

    async def reload(self) -> dict[str, Any]:
        """Reload proxy configuration from settings and restart sidecar if needed."""
        async with self._lock:
            self.stop_sync()
            self._in_use.clear()
            self._nodes_by_name.clear()
            self._custom_urls.clear()
            self._sidecar_error = ""

            settings = await self.db.get_settings()
            self._mode = str(settings.get("proxy_mode") or "flclash_mihomo")
            exclude_hk = bool(settings.get("exclude_hk_nodes", True))
            base_port = int(settings.get("mihomo_base_port", 21100))

            if self._mode == "fixed":
                fixed_url = str(settings.get("fixed_proxy_url") or "http://127.0.0.1:7890").strip()
                node_info = {
                    "name": "Fixed Local Proxy",
                    "node_type": "fixed",
                    "region": "US",
                    "local_port": 0,
                    "enabled": True,
                }
                self._custom_urls[node_info["name"]] = fixed_url
                self._nodes_by_name[node_info["name"]] = node_info
                await self.db.upsert_proxy_nodes([node_info])
                return self.status_summary

            if self._mode == "custom_list":
                raw_text = str(settings.get("custom_proxies_text") or "")
                nodes: list[dict[str, Any]] = []
                for idx, line in enumerate(raw_text.splitlines(), start=1):
                    url = parse_custom_proxy_line(line)
                    if not url:
                        continue
                    name = f"Custom-{idx:02d}"
                    region, _, _ = detect_region(line)
                    info = {
                        "name": name,
                        "node_type": "custom",
                        "region": region,
                        "local_port": 0,
                        "enabled": True,
                    }
                    self._custom_urls[name] = url
                    self._nodes_by_name[name] = info
                    nodes.append(info)
                await self.db.upsert_proxy_nodes(nodes)
                return self.status_summary

            # Default: flclash_mihomo (Clash/Mihomo subscription YAML + sidecar)
            custom_path = str(settings.get("flclash_profile_path") or "").strip()
            yaml_path = Path(custom_path) if custom_path else discover_clash_profile_path()
            if not yaml_path or not yaml_path.exists():
                self._sidecar_error = (
                    "未找到 Clash/Mihomo 订阅 YAML，请在「代理节点池」上传 YAML 或在设置中指定路径"
                )
                return self.status_summary

            self._active_profile_path = str(yaml_path)
            proxies = parse_clash_proxies(yaml_path)
            if not proxies:
                self._sidecar_error = f"未能从 {yaml_path.name} 解析出有效代理节点"
                return self.status_summary

            existing_rows = {r["name"]: r for r in await self.db.list_proxy_nodes()}
            db_nodes: list[dict[str, Any]] = []
            listeners: list[dict[str, Any]] = []

            for idx, p in enumerate(proxies):
                name = str(p["name"])
                ptype = str(p.get("type", ""))
                region, _, _ = detect_region(name)
                port = base_port + idx
                if name in existing_rows:
                    enabled = bool(existing_rows[name]["enabled"])
                else:
                    enabled = not (exclude_hk and is_hk_node(name))

                info = {
                    "name": name,
                    "node_type": ptype,
                    "region": region,
                    "local_port": port,
                    "enabled": enabled,
                }
                self._nodes_by_name[name] = info
                db_nodes.append(info)
                listeners.append(
                    {
                        "name": f"in-{idx}",
                        "type": "mixed",
                        "port": port,
                        "listen": "127.0.0.1",
                        "proxy": name,
                    }
                )

            await self.db.upsert_proxy_nodes(db_nodes)

            if not self.mihomo_bin.exists():
                self._sidecar_error = (
                    f"未找到 {self.mihomo_bin.name}，请点击「一键下载 Mihomo」或运行 "
                    "`uv run python -m muse_harvester.download_mihomo`"
                )
                return self.status_summary

            if os.name != "nt":
                try:
                    mode = self.mihomo_bin.stat().st_mode
                    self.mihomo_bin.chmod(mode | stat.S_IXUSR)
                except OSError:
                    pass

            ensure_dirs()
            cfg = {
                "allow-lan": False,
                "mode": "direct",
                "log-level": "warning",
                "ipv6": False,
                "find-process-mode": "off",
                "proxies": proxies,
                "listeners": listeners,
            }
            cfg_path = MIHOMO_DIR / "config.yaml"
            cfg_path.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")

            log_file = (MIHOMO_DIR / "mihomo.log").open("wb")
            popen_kwargs: dict[str, Any] = {
                "stdout": log_file,
                "stderr": subprocess.STDOUT,
            }
            if os.name == "nt":
                popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            try:
                self._proc = subprocess.Popen(
                    [str(self.mihomo_bin), "-d", str(MIHOMO_DIR), "-f", str(cfg_path)],
                    **popen_kwargs,
                )
            except Exception as exc:
                self._sidecar_error = f"启动 mihomo 失败: {exc}"
                return self.status_summary

            first_port = base_port
            ready = False
            for _ in range(25):
                if self._proc.poll() is not None:
                    self._sidecar_error = "mihomo 启动后异常退出，请检查 data/mihomo/mihomo.log"
                    return self.status_summary
                try:
                    with socket.create_connection(("127.0.0.1", first_port), timeout=0.2):
                        ready = True
                        break
                except OSError:
                    await asyncio.sleep(0.2)

            if not ready:
                self._sidecar_error = f"mihomo 监听端口 {first_port} 未就绪"
            return self.status_summary

    def get_proxy_url(self, name: str) -> str | None:
        if name in self._custom_urls:
            return self._custom_urls[name]
        info = self._nodes_by_name.get(name)
        if not info or not info.get("local_port"):
            return None
        return f"http://127.0.0.1:{info['local_port']}"

    async def acquire_lease(self, exclude_names: set[str] | None = None) -> ProxyLease | None:
        """Acquire an exclusive enabled, non-cooled-down proxy node for a worker."""
        exclude = exclude_names or set()
        async with self._lock:
            rows = await self.db.list_proxy_nodes()
            now = datetime.now(UTC)
            candidates: list[dict[str, Any]] = []

            for r in rows:
                name = r["name"]
                if not r["enabled"]:
                    continue
                if name in exclude:
                    continue
                if self._mode != "fixed" and name in self._in_use:
                    continue
                cd = r.get("cooldown_until")
                if cd:
                    try:
                        cd_dt = datetime.strptime(cd, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
                        if cd_dt > now:
                            continue
                    except ValueError:
                        pass
                proxy_url = self.get_proxy_url(name)
                if not proxy_url:
                    continue
                candidates.append(r)

            if not candidates:
                return None

            candidates.sort(
                key=lambda r: (
                    r.get("total_used", 0),
                    r.get("latency_ms") if (r.get("latency_ms") or 0) > 0 else 99999,
                    r["name"],
                )
            )
            chosen = candidates[self._rr_index % min(len(candidates), 3)]
            self._rr_index += 1
            name = chosen["name"]
            self._in_use.add(name)
            region, tz, loc = detect_region(name)
            await self.db.update_proxy_node_metrics(name, inc_used=True)
            return ProxyLease(
                name=name,
                proxy_url=self.get_proxy_url(name) or "",
                region=region,
                timezone_id=tz,
                locale=loc,
                local_port=int(chosen.get("local_port") or 0),
            )

    async def release_lease(self, name: str) -> None:
        async with self._lock:
            self._in_use.discard(name)

    async def report_node_success(self, name: str) -> None:
        await self.db.update_proxy_node_metrics(name, risk_hits=0, clear_cooldown=True, last_error="")

    async def report_node_risk(self, name: str, reason: str) -> bool:
        """Increment risk counter on node; put into cooldown if threshold reached. Returns True if cooled down."""
        settings = await self.db.get_settings()
        threshold = int(settings.get("node_risk_threshold", 2))
        cooldown_sec = int(settings.get("node_cooldown_sec", 600))
        rows = {r["name"]: r for r in await self.db.list_proxy_nodes()}
        row = rows.get(name)
        if not row:
            return False
        hits = int(row.get("risk_hits", 0)) + 1
        if hits >= threshold:
            until = (datetime.now(UTC) + timedelta(seconds=cooldown_sec)).strftime("%Y-%m-%d %H:%M:%S")
            await self.db.update_proxy_node_metrics(
                name,
                risk_hits=hits,
                cooldown_until=until,
                last_error=f"触发风控冷却({hits}次): {reason[:120]}",
            )
            return True
        await self.db.update_proxy_node_metrics(name, risk_hits=hits, last_error=reason[:120])
        return False

    async def test_node_latency(self, name: str, test_url: str = "https://muse.ai/") -> dict[str, Any]:
        proxy_url = self.get_proxy_url(name)
        if not proxy_url:
            return {"name": name, "ok": False, "latency_ms": -1, "error": "代理未就绪"}
        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(
                proxy=proxy_url,
                timeout=12.0,
                follow_redirects=True,
                trust_env=False,
            ) as client:
                resp = await client.get(test_url, headers={"User-Agent": "Mozilla/5.0"})
                ms = int((time.perf_counter() - start) * 1000)
                ok = resp.status_code < 500
                await self.db.update_proxy_node_metrics(
                    name,
                    latency_ms=ms if ok else -1,
                    last_error="" if ok else f"HTTP {resp.status_code}",
                )
                return {"name": name, "ok": ok, "status_code": resp.status_code, "latency_ms": ms}
        except Exception as exc:
            await self.db.update_proxy_node_metrics(name, latency_ms=-1, last_error=str(exc)[:120])
            return {"name": name, "ok": False, "latency_ms": -1, "error": str(exc)[:120]}

    async def test_all_nodes(self, only_enabled: bool = False) -> list[dict[str, Any]]:
        rows = await self.db.list_proxy_nodes()
        targets = [r["name"] for r in rows if (not only_enabled or r["enabled"])]
        sem = asyncio.Semaphore(6)

        async def _run(n: str) -> dict[str, Any]:
            async with sem:
                return await self.test_node_latency(n)

        return list(await asyncio.gather(*(_run(n) for n in targets)))
