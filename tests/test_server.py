from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from muse_harvester import server
from muse_harvester.browser_worker import choose_auth_action, classify_page_snapshot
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
            "账号：u3@example.net----密码：Secret#789----备用验证码网址：https://mail.example.com/a/u3@example.net----【教程】\n"
            "u4@example.com:OnlyPwd#456\n"
            "Format comment line should be ignored\n"
        )
        imp = client.post(
            "/api/accounts/import",
            json={"text": sample, "source_name": "unit.txt", "import_existing_cookies": True},
        )
        assert imp.status_code == 200
        assert imp.json()["inserted"] == 4
        assert imp.json()["skipped_lines"] == 1

        lst = client.get("/api/accounts").json()
        assert len(lst["items"]) == 4
        assert lst["stats"]["counts"]["pending"] == 3
        assert lst["stats"]["counts"]["success"] == 1

        # Ensure plaintext passwords are NEVER exposed in the list endpoint
        by_email = {item["email"]: item for item in lst["items"]}
        for item in lst["items"]:
            assert "password" not in item
        assert by_email["u1@example.com"]["credential_type"] == "mail"
        assert by_email["u3@example.net"]["credential_type"] == "hybrid"
        assert by_email["u4@example.com"]["credential_type"] == "password"

        # Detail endpoint exposes password on demand
        det = client.get(f"/api/accounts/{by_email['u3@example.net']['id']}/detail")
        assert det.status_code == 200
        assert det.json()["password"] == "Secret#789"
        assert det.json()["mail_url"] == "https://mail.example.com/a/u3@example.net"

        exp_m2a = client.get("/api/export/muse2api_txt")
        assert exp_m2a.status_code == 200
        assert "u2@example.org | hatch_sess=abc123" in exp_m2a.text

        exp_failed = client.get("/api/export/failed_txt")
        assert exp_failed.status_code == 200
        assert "u1@example.com----https://mail.example.com/api/mail/111----pending----" in exp_failed.text
        assert "u3@example.net----Secret#789----https://mail.example.com/a/u3@example.net----pending----" in exp_failed.text
        assert "u4@example.com----OnlyPwd#456----pending----" in exp_failed.text

        upd = client.put(
            "/api/settings",
            json={"settings": {"concurrency": 3, "delay_min_sec": 15, "hybrid_login_preference": "mail_first"}},
        )
        assert upd.status_code == 200
        assert upd.json()["concurrency"] == 3
        assert upd.json()["hybrid_login_preference"] == "mail_first"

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


def test_choose_auth_action_strategy():
    # Hybrid with password_first (default): switch from OTP to password; use password directly on password prompt
    assert choose_auth_action("otp_prompt", has_password=True, has_mail_url=True, hybrid_preference="password_first") == "switch_to_password"
    assert choose_auth_action("password_prompt", has_password=True, has_mail_url=True, hybrid_preference="password_first") == "use_password"

    # Hybrid with mail_first: use OTP on otp_prompt; try switching to OTP on password_prompt
    assert choose_auth_action("otp_prompt", has_password=True, has_mail_url=True, hybrid_preference="mail_first") == "use_otp"
    assert choose_auth_action("password_prompt", has_password=True, has_mail_url=True, hybrid_preference="mail_first") == "switch_to_otp"

    # Password-only
    assert choose_auth_action("otp_prompt", has_password=True, has_mail_url=False, hybrid_preference="mail_first") == "switch_to_password"
    assert choose_auth_action("password_prompt", has_password=True, has_mail_url=False, hybrid_preference="mail_first") == "use_password"

    # Mail-only
    assert choose_auth_action("otp_prompt", has_password=False, has_mail_url=True, hybrid_preference="password_first") == "use_otp"
    assert choose_auth_action("password_prompt", has_password=False, has_mail_url=True, hybrid_preference="password_first") == "switch_to_otp"


def test_classify_page_snapshot_avoids_landing_whatsapp_false_positive_and_splits_2fa():
    # Landing page with marketing copy mentioning WhatsApp must stay "landing", never "2fa"
    st, _ = classify_page_snapshot(
        url="https://muse.ai/",
        title="Muse",
        text="Muse, AI that gets it done for you. Log in or create an account. Works with WhatsApp and Gmail.",
        alerts="",
        iframes=[],
        has_otp=False,
        has_email=True,
        has_pwd=False,
    )
    assert st == "landing"

    # Two-factor email challenge must classify as otp_prompt so auto-OTP handles it
    st2, _ = classify_page_snapshot(
        url="https://muse.ai/login",
        title="Muse",
        text="Two-factor authentication. Enter the 6-digit code we sent to u***@example.com. Resend code",
        alerts="",
        iframes=[],
        has_otp=True,
        has_email=False,
        has_pwd=False,
    )
    assert st2 == "otp_prompt"

    # External 2FA (authenticator app / WhatsApp code) classifies as 2fa (triggers Try another way -> email)
    st3, _ = classify_page_snapshot(
        url="https://muse.ai/login",
        title="Muse",
        text="Two-factor authentication. Enter the 6-digit code from your authenticator app. Try another way",
        alerts="",
        iframes=[],
        has_otp=True,
        has_email=False,
        has_pwd=False,
    )
    assert st3 == "2fa"

    st4, _ = classify_page_snapshot(
        url="https://muse.ai/login",
        title="Muse",
        text="We sent a code via WhatsApp. Enter code to continue.",
        alerts="",
        iframes=[],
        has_otp=True,
        has_email=False,
        has_pwd=False,
    )
    assert st4 == "2fa"

    # Wrong password and Add card checks
    st5, _ = classify_page_snapshot(
        url="https://muse.ai/login",
        title="Muse",
        text="Enter your password",
        alerts="The password you entered is incorrect.",
        iframes=[],
        has_otp=False,
        has_email=False,
        has_pwd=True,
    )
    assert st5 == "wrong_password"

    st6, _ = classify_page_snapshot(
        url="https://muse.ai/billing",
        title="Muse",
        text="Add a card to verify your account",
        alerts="",
        iframes=[],
        has_otp=False,
        has_email=False,
        has_pwd=False,
    )
    assert st6 == "verify"
