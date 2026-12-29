from pathlib import Path

import pytest

from muse_harvester.db import Database
from muse_harvester.models import AccountStatus, ParsedAccount


@pytest.mark.asyncio
async def test_db_import_dedup_and_state(tmp_path: Path):
    db = Database(tmp_path / "test.db")
    await db.init()

    res1 = await db.import_accounts(
        [
            ParsedAccount(email="alpha@example.com", mail_url="https://mail.example.com/1", source_file="f1.txt"),
            ParsedAccount(email="beta@example.com", mail_url="https://mail.example.com/2", source_file="f1.txt"),
        ]
    )
    assert res1 == {"inserted": 2, "duplicates": 0}

    res2 = await db.import_accounts(
        [
            ParsedAccount(email="ALPHA@example.com", mail_url="https://mail.example.com/1", source_file="f2.txt"),
            ParsedAccount(email="gamma@example.com", mail_url="https://mail.example.com/3", source_file="f2.txt"),
        ]
    )
    assert res2 == {"inserted": 1, "duplicates": 1}

    accounts = await db.list_accounts()
    assert len(accounts) == 3

    await db.save_account_result(
        accounts[0]["id"],
        AccountStatus.SUCCESS,
        reason="ok",
        cookies=[{"name": "hatch_sess", "value": "val1", "domain": ".muse.ai"}],
        cookie_valid=1,
    )
    updated = await db.get_account(accounts[0]["id"])
    assert updated is not None
    assert updated["status"] == "success"
    assert updated["hatch_sess"] == "val1"
    assert updated["cookie_valid"] == 1

    await db.update_cookie_validation(accounts[0]["id"], is_valid=False, requeue_if_invalid=True)
    requeued = await db.get_account(accounts[0]["id"])
    assert requeued is not None
    assert requeued["status"] == "pending"
    assert requeued["cookie_valid"] == 0

    await db.close()
