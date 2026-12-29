from muse_harvester.mail_client import parse_mail_response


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


def test_parse_json_fallback():
    body = '{"subject": "Use code 492018 to log in", "date": "2026-12-29T10:00:00Z", "text": "Your code is 492018"}'
    snap = parse_mail_response("application/json", body)
    assert snap.code == "492018"
    assert snap.timestamp == "2026-12-29T10:00:00Z"
