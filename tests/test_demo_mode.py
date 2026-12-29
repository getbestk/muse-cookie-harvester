import asyncio
from pathlib import Path

import pytest

from muse_harvester.db import Database
from muse_harvester.demo import DemoBatchOrchestrator, DemoProxyManager, seed_demo_database
from muse_harvester.orchestrator import EventBus


@pytest.mark.asyncio
async def test_demo_mode_seed_and_simulated_batch(tmp_path: Path):
    db = Database(tmp_path / "demo.db")
    await db.init()
    await seed_demo_database(db)

    stats = await db.get_stats()
    assert stats["total"] == 8
    assert stats["counts"]["pending"] == 4
    assert stats["counts"]["success"] == 2

    pm = DemoProxyManager(db)
    summary = await pm.reload()
    assert summary["sidecar_running"] is True
    assert summary["node_count"] == 8

    lat = await pm.test_node_latency("US-West-01")
    assert lat["ok"] is True
    assert lat["latency_ms"] > 0

    # Test simulated batch run on 1 pending account
    bus = EventBus()
    orch = DemoBatchOrchestrator(db, pm, bus)
    await db.update_settings({"delay_min_sec": 0, "delay_max_sec": 0})
    await orch.start_batch(statuses=["pending"], limit=1)
    for _ in range(40):
        if orch.get_status()["state"] == "idle":
            break
        await asyncio.sleep(0.25)

    assert orch.get_status()["state"] == "idle"
    after = await db.get_stats()
    assert after["counts"]["success"] == 3

    val = await orch.validate_cookies_batch()
    assert val["valid"] == 3
    assert val["invalid"] == 0

    await db.close()
