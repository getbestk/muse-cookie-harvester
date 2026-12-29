from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from muse_harvester import server
from muse_harvester.db import Database
from muse_harvester.orchestrator import BatchOrchestrator, EventBus
from muse_harvester.proxy_manager import ProxyManager


def test_fastapi_endpoints_import_and_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    test_db = Database(tmp_path / "api_test.db")
    test_bus = EventBus()
    test_pm = ProxyManager(test_db, mihomo_bin=tmp_path / "nonexistent_mihomo.exe")
    test_orch = BatchOrchestrator(test_db, test_pm, test_bus)

    monkeypatch.setattr(server, "db", test_db)
    monkeypatch.setattr(server, "event_bus", test_bus)
    monkeypatch.setattr(server, "proxy_manager", test_pm)
    monkeypatch.setattr(server, "orchestrator", test_orch)
    monkeypatch.setattr(server, "UPLOADED_CLASH_YAML", tmp_path / "uploaded_profile.yaml")

    with TestClient(server.app) as client:
        r = client.get("/")
        assert r.status_code == 200
        assert "Muse Cookie Harvester" in r.text or "Muse Harvester" in r.text

        sample = (
            "u1@example.com----https://mail.example.com/api/mail/111\n"
            'u2@example.org----https://mail.example.com/api/mail/222----[{"name":"hatch_sess","value":"abc123","domain":".muse.ai"}]\n'
            "Format comment line should be ignored\n"
        )
        imp = client.post(
            "/api/accounts/import",
            json={"text": sample, "source_name": "unit.txt", "import_existing_cookies": True},
        )
        assert imp.status_code == 200
        assert imp.json()["inserted"] == 2
        assert imp.json()["skipped_lines"] == 1

        lst = client.get("/api/accounts").json()
        assert len(lst["items"]) == 2
        assert lst["stats"]["counts"]["pending"] == 1
        assert lst["stats"]["counts"]["success"] == 1

        exp_m2a = client.get("/api/export/muse2api_txt")
        assert exp_m2a.status_code == 200
        assert "u2@example.org | hatch_sess=abc123" in exp_m2a.text

        exp_failed = client.get("/api/export/failed_txt")
        assert exp_failed.status_code == 200
        assert "u1@example.com----https://mail.example.com/api/mail/111----pending----" in exp_failed.text

        upd = client.put("/api/settings", json={"settings": {"concurrency": 3, "delay_min_sec": 15}})
        assert upd.status_code == 200
        assert upd.json()["concurrency"] == 3

        # Upload Clash YAML test
        clash_yaml = (
            "proxies:\n"
            "  - name: US-Node-1\n"
            "    type: ss\n"
            "    server: 1.2.3.4\n"
            "    port: 443\n"
            "    cipher: aes-256-gcm\n"
            "    password: demo\n"
        )
        up = client.post(
            "/api/proxies/upload-yaml",
            files={"file": ("sub.yaml", clash_yaml.encode("utf-8"), "text/yaml")},
        )
        assert up.status_code == 200
        assert up.json()["parsed_nodes"] == 1
