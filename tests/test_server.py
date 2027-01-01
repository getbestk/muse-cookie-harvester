from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from muse_harvester import server
from muse_harvester.browser_worker import choose_auth_action, classify_page_snapshot, evaluate_session_payload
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
        assert "no-store" in r.headers.get("cache-control", "")
        assert "Muse Cookie Harvester" in r.text or "Muse Harvester" in r.text

        js = client.get("/static/app.js")
        assert js.status_code == 200
        assert "no-store" in js.headers.get("cache-control", "")
        assert "hybrid_login_preference" in js.text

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

        # Default export only exports success + cookie_valid==1 (u2 has cookie_valid=None so excluded by default)
        exp_m2a_default = client.get("/api/export/muse2api_txt")
        assert exp_m2a_default.status_code == 200
        assert exp_m2a_default.text == ""

        # Explicit valid_only=false includes unchecked imported cookies
        exp_m2a_all = client.get("/api/export/muse2api_txt?valid_only=false")
        assert exp_m2a_all.status_code == 200
        assert "u2@example.org | hatch_sess=abc123" in exp_m2a_all.text

        # Mark u2 valid and u3 success+expired to verify strict valid_only filtering and ?ids= selection
        import asyncio

        u2_id = by_email["u2@example.org"]["id"]
        u3_id = by_email["u3@example.net"]["id"]
        asyncio.run(test_db.update_cookie_validation(u2_id, is_valid=True, reason="valid"))
        asyncio.run(
            test_db.save_account_result(
                u3_id,
                server.AccountStatus.SUCCESS,
                reason="expired",
                cookies=[{"name": "hatch_sess", "value": "expired999", "domain": ".muse.ai"}],
                cookie_valid=0,
            )
        )

        exp_m2a_valid = client.get("/api/export/muse2api_txt")
        assert exp_m2a_valid.status_code == 200
        assert "u2@example.org | hatch_sess=abc123" in exp_m2a_valid.text
        assert "u3@example.net" not in exp_m2a_valid.text

        # Selected export by ids (selecting only expired u3 with valid_only=true -> empty; selecting u2 -> included)
        exp_sel_expired = client.get(f"/api/export/muse2api_txt?ids={u3_id}")
        assert exp_sel_expired.status_code == 200
        assert exp_sel_expired.text == ""

        exp_sel_valid = client.get(f"/api/export/muse2api_txt?ids={u2_id},{u3_id}")
        assert exp_sel_valid.status_code == 200
        assert "u2@example.org | hatch_sess=abc123" in exp_sel_valid.text
        assert "u3@example.net" not in exp_sel_valid.text
        assert 'filename="muse2api_accounts_selected.txt"' in exp_sel_valid.headers.get("content-disposition", "")

        # Push endpoint also enforces valid_only=True by default and supports account_ids
        monkeypatch.setattr(server, "DEMO_MODE", True)
        push_bad = client.post(
            "/api/export/push-muse2api",
            json={"gateway_url": "http://127.0.0.1:18610", "account_ids": [u3_id]},
        )
        assert push_bad.status_code == 400

        push_ok = client.post(
            "/api/export/push-muse2api",
            json={"gateway_url": "http://127.0.0.1:18610", "account_ids": [u2_id, u3_id]},
        )
        assert push_ok.status_code == 200
        assert push_ok.json()["total"] == 1
        assert push_ok.json()["details"][0]["email"] == "u2@example.org"

        exp_failed = client.get("/api/export/failed_txt")
        assert exp_failed.status_code == 200
        assert "u1@example.com----https://mail.example.com/api/mail/111----pending----" in exp_failed.text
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

        # Mail tester & learned rules endpoints
        mt = client.post("/api/mail/test", json={"mail_url": "https://mail.example.com/a/u1@example.com"})
        assert mt.status_code == 200
        assert mt.json()["code"] == "839204"

        asyncio.run(
            test_db.upsert_mail_rule(
                "learned.example.com",
                mode="http_template",
                url_template="https://learned.example.com/api/{email_encoded}",
                sample_url="https://learned.example.com/u/a@example.com",
            )
        )
        rules_res = client.get("/api/mail/rules")
        assert rules_res.status_code == 200
        assert len(rules_res.json()["items"]) == 1

        del_res = client.delete("/api/mail/rules/learned.example.com")
        assert del_res.status_code == 200
        assert del_res.json()["deleted"] == 1
        assert del_res.json()["items"] == []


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


def test_evaluate_session_payload_rejects_checkpoint_and_disabled_vm():
    ok1, msg1, k1 = evaluate_session_payload(
        {"status": "assigned", "vm_id": "15cbdf0d-1234", "vm_state": "UNKNOWN"}
    )
    assert ok1 is True and k1 == "valid" and "15cbdf0d" in msg1

    ok2, msg2, k2 = evaluate_session_payload(
        {"status": "unavailable", "vm_resolution_issue": {"kind": "retryable", "lookupFailure": "checkpoint_required"}}
    )
    assert ok2 is False and k2 == "checkpoint_required" and "checkpoint_required" in msg2

    ok3, msg3, k3 = evaluate_session_payload(
        {"status": "assigned", "vm_id": "ce993733-2298", "vm_state": "DISABLED"}
    )
    assert ok3 is False and k3 == "vm_disabled" and "DISABLED" in msg3

    ok4, msg4, k4 = evaluate_session_payload({"status": "unavailable"})
    assert ok4 is False and k4 == "unavailable"
