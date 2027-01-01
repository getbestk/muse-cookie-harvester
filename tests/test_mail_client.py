import pytest

from muse_harvester.mail_client import (
    MailClient,
    MailSnapshot,
    parse_mail_response,
    resolve_spa_code_endpoint,
    resolve_tempmail_plus_target,
)


def test_parse_xmmail_login_code():
    html = """
    <html><body>
      <div class="mail-subject">Use code 811325 to log in</div>
      <div class="sender-address">&lt;notification@email.meta.com&gt;</div>
      <div class="meta-item"><span class="meta-label">时间:</span> <span class="meta-value">2026/12/23 15:01:50</span></div>
      <div class="mail-content">Hi Owen, Login code 811325</div>
    </body></html>
    """
    snap = parse_mail_response("text/html; charset=utf-8", html)
    assert snap.code == "811325"
    assert snap.timestamp == "2026/12/23 15:01:50"
    assert not snap.is_suspended_notice
    assert not snap.is_empty


def test_parse_xmmail_suspended_notice():
    html = """
    <html><body>
      <div class="mail-subject">Action needed on your Meta Account</div>
      <div class="sender-address">&lt;notification@email.meta.com&gt;</div>
      <div class="meta-item"><span class="meta-label">时间:</span> <span class="meta-value">2026/12/29 01:26:30</span></div>
      <div class="mail-content">You have 30 days to take action. Confirm you're human to use your profile.</div>
    </body></html>
    """
    snap = parse_mail_response("text/html; charset=utf-8", html)
    assert snap.code is None
    assert snap.is_suspended_notice is True


def test_parse_json_fallback_and_spa_shapes():
    body = '{"subject": "Use code 492018 to log in", "date": "2026-12-29T10:00:00Z", "text": "Your code is 492018"}'
    snap = parse_mail_response("application/json", body)
    assert snap.code == "492018"
    assert snap.timestamp == "2026-12-29T10:00:00Z"

    spa_ok_8digit = (
        '{"status_code":0,"data":{"status":"ok","account":"u@example.com",'
        '"code":"87243190","subject":"Use code 87243190 to log in","received_at":"2026-12-30T15:50:18.429Z"}}'
    )
    snap2 = parse_mail_response("application/json; charset=utf-8", spa_ok_8digit)
    assert snap2.code == "87243190"
    assert snap2.timestamp == "2026-12-30T15:50:18.429Z"
    assert not snap2.is_empty
    assert not snap2.is_invalid_mailbox

    spa_waiting = '{"status_code":0,"data":{"status":"waiting","account":"u@example.com"}}'
    snap_w = parse_mail_response("application/json", spa_waiting)
    assert snap_w.code is None
    assert snap_w.is_empty is True
    assert snap_w.is_invalid_mailbox is False

    spa_invalid = (
        '{"status_code":0,"data":{"status":"invalid","reason":"mailbox_alias_deleted","message":"alias removed"}}'
    )
    snap_inv = parse_mail_response("application/json", spa_invalid)
    assert snap_inv.code is None
    assert snap_inv.is_invalid_mailbox is True
    assert "alias removed" in snap_inv.invalid_reason


def test_resolve_spa_code_endpoint():
    spa_html = '<script>const API_BASE = ""; fetch(API_BASE + "/api/v1/code/" + token);</script>'
    resolved = resolve_spa_code_endpoint("https://mail.example.com/a/user@dummy.com", spa_html)
    assert resolved == "https://mail.example.com/api/v1/code/user%40dummy.com?format=json"

    spa_html_custom_base = '<script>const API_BASE = "https://api.example.com"; fetch("/api/v1/code/");</script>'
    resolved2 = resolve_spa_code_endpoint("https://mail.example.com/a/tok123", spa_html_custom_base)
    assert resolved2 == "https://api.example.com/api/v1/code/tok123?format=json"

    assert resolve_spa_code_endpoint("https://mail.example.com/normal", "<html><body>hello</body></html>") is None


def test_resolve_and_parse_tempmail_plus():
    assert resolve_tempmail_plus_target("https://tempmail.plus/en/?alice@example.com") == (
        "https://tempmail.plus",
        "alice@example.com",
        "",
    )
    assert resolve_tempmail_plus_target("https://tempmail.plus/zh/?email=bob@example.org&epin=4321") == (
        "https://tempmail.plus",
        "bob@example.org",
        "4321",
    )
    assert resolve_tempmail_plus_target("https://tempmail.plus/en/#!carol@example.net") == (
        "https://tempmail.plus",
        "carol@example.net",
        "",
    )
    assert resolve_tempmail_plus_target("https://mail.example.com/en/?alice@example.com") is None

    list_json = (
        '{"count":2,"first_id":998877,"mail_list":['
        '{"mail_id":998877,"from_mail":"notification@email.meta.com","subject":"Use code 654321 to log in","time":"2027-01-01 13:35:10"}'
        '],"result":true}'
    )
    snap = parse_mail_response("application/json", list_json)
    assert snap.code == "654321"
    assert snap.timestamp == "2027-01-01 13:35:10"
    assert not snap.is_empty

    empty_json = '{"count":0,"first_id":0,"mail_list":[],"result":true}'
    snap_empty = parse_mail_response("application/json", empty_json)
    assert snap_empty.is_empty is True
    assert snap_empty.code is None


@pytest.mark.asyncio
async def test_wait_for_new_code_skips_excluded_rejected_code(monkeypatch: pytest.MonkeyPatch):
    snaps = iter(
        [
            MailSnapshot(code="111111", timestamp="t1", fingerprint="fp1", subject="Use code 111111"),
            MailSnapshot(code="222222", timestamp="t2", fingerprint="fp2", subject="Use code 222222"),
        ]
    )
    mc = MailClient()

    async def _fake_fetch(_url: str) -> MailSnapshot:
        return next(snaps)

    monkeypatch.setattr(mc, "fetch_snapshot", _fake_fetch)
    code, snap = await mc.wait_for_new_code(
        mail_url="https://mail.example.com/a/test",
        baseline=None,
        timeout_sec=5,
        interval_sec=0,
        exclude_codes={"111111"},
    )
    assert code == "222222"
    assert snap is not None and snap.fingerprint == "fp2"
