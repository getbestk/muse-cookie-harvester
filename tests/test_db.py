from pathlib import Path

import aiosqlite
import pytest

from muse_harvester.db import Database
from muse_harvester.models import AccountStatus, ParsedAccount


@pytest.mark.asyncio
async def test_db_import_dedup_smart_merge_and_state(tmp_path: Path):
    db = Database(tmp_path / "test.db")
    await db.init()

    res1 = await db.import_accounts(
        [
            ParsedAccount(email="alpha@example.com", mail_url="https://mail.example.com/1", source_file="f1.txt"),
            ParsedAccount(email="beta@example.com", mail_url="https://mail.example.com/2", source_file="f1.txt"),
        ]
    )
    assert res1 == {"inserted": 2, "updated": 0, "duplicates": 0}

    # Identical re-import counts as duplicate
    res2 = await db.import_accounts(
        [
            ParsedAccount(email="ALPHA@example.com", mail_url="https://mail.example.com/1", source_file="f2.txt"),
            ParsedAccount(email="gamma@example.com", mail_url="https://mail.example.com/3", source_file="f2.txt"),
        ]
    )
    assert res2 == {"inserted": 1, "updated": 0, "duplicates": 1}

    accounts = await db.list_accounts()
    assert len(accounts) == 3

    # Mark alpha as success and beta as wrong_password
    await db.save_account_result(
        accounts[0]["id"],
        AccountStatus.SUCCESS,
        reason="ok",
        cookies=[{"name": "hatch_sess", "value": "val1", "domain": ".muse.ai"}],
        cookie_valid=1,
    )
    await db.save_account_result(
        accounts[1]["id"],
        AccountStatus.WRONG_PASSWORD,
        reason="wrong password",
    )

    # Smart merge: enrich alpha (success) with password -> stays success & keeps cookies;
    # enrich beta (wrong_password) with new password -> merges and resets to pending.
    res3 = await db.import_accounts(
        [
            ParsedAccount(email="alpha@example.com", password="NewAlpha#123", source_file="f3.txt"),
            ParsedAccount(email="beta@example.com", password="FixedBeta#456", source_file="f3.txt"),
        ]
    )
    assert res3 == {"inserted": 0, "updated": 2, "duplicates": 0}

    alpha = await db.get_account(accounts[0]["id"])
    beta = await db.get_account(accounts[1]["id"])
    assert alpha is not None and beta is not None
    assert alpha["status"] == "success"
    assert alpha["password"] == "NewAlpha#123"
    assert alpha["mail_url"] == "https://mail.example.com/1"
    assert alpha["hatch_sess"] == "val1"

    assert beta["status"] == "pending"
    assert beta["password"] == "FixedBeta#456"
    assert beta["mail_url"] == "https://mail.example.com/2"
    assert beta["reason"] == ""

    await db.update_cookie_validation(accounts[0]["id"], is_valid=False, requeue_if_invalid=True)
    requeued = await db.get_account(accounts[0]["id"])
    assert requeued is not None
    assert requeued["status"] == "pending"
    assert requeued["cookie_valid"] == 0

    await db.close()


@pytest.mark.asyncio
async def test_db_migrates_legacy_schema_without_password(tmp_path: Path):
    db_file = tmp_path / "legacy.db"
    async with aiosqlite.connect(str(db_file)) as conn:
        await conn.execute(
            """
            CREATE TABLE accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                mail_url TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                reason TEXT NOT NULL DEFAULT '',
                source_file TEXT NOT NULL DEFAULT '',
                cookies_json TEXT NOT NULL DEFAULT '',
                hatch_sess TEXT NOT NULL DEFAULT '',
                cookie_header TEXT NOT NULL DEFAULT '',
                cookie_valid INTEGER DEFAULT NULL,
                last_checked_at TEXT DEFAULT NULL,
                last_proxy_node TEXT NOT NULL DEFAULT '',
                screenshot_path TEXT NOT NULL DEFAULT '',
                attempts INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        await conn.execute(
            "INSERT INTO accounts (email, mail_url, created_at, updated_at) VALUES (?, ?, ?, ?)",
            ("old@example.com", "https://mail.example.com/old", "2026-01-01 00:00:00", "2026-01-01 00:00:00"),
        )
        await conn.commit()

    db = Database(db_file)
    await db.init()
    rows = await db.list_accounts()
    assert len(rows) == 1
    assert rows[0]["password"] == ""
    assert rows[0]["mail_url"] == "https://mail.example.com/old"
    await db.close()


@pytest.mark.asyncio
async def test_db_mail_rules_persistence_and_auto_invalidation(tmp_path: Path):
    db = Database(tmp_path / "rules.db")
    await db.init()

    await db.upsert_mail_rule(
        "newmail.example.com",
        mode="http_template",
        url_template="https://newmail.example.com/api/get?e={email_encoded}",
        sample_url="https://newmail.example.com/u/a@example.com",
    )
    rule = await db.get_mail_rule("NEWMAIL.EXAMPLE.COM")
    assert rule is not None
    assert rule["mode"] == "http_template"
    assert rule["fail_count"] == 0

    # 1st failure increments fail_count; 2nd failure auto-deletes rule so L2 can re-learn
    assert await db.record_mail_rule_failure("newmail.example.com", max_failures=2) is False
    assert (await db.get_mail_rule("newmail.example.com"))["fail_count"] == 1
    assert await db.record_mail_rule_failure("newmail.example.com", max_failures=2) is True
    assert await db.get_mail_rule("newmail.example.com") is None

    await db.close()
