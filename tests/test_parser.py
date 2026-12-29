from muse_harvester.parser import parse_accounts_text


def test_parse_standard_and_tutorial_lines():
    sample = """
user1@example.com----https://mail.example.com/api/mail/demo-uuid-0001

user2@example.org---https://mail.example.com/api/mail/demo-uuid-0002
user1@example.com----https://mail.example.com/api/mail/duplicate-should-skip

Format note: email----mail_api_url----optional_cookies_json
"""
    accounts, skipped = parse_accounts_text(sample, "sample.txt")
    assert len(accounts) == 2
    assert skipped == 1
    assert accounts[0].email == "user1@example.com"
    assert accounts[0].mail_url.endswith("demo-uuid-0001")
    assert accounts[1].email == "user2@example.org"


def test_parse_with_existing_cookies_column():
    sample = (
        'user3@example.net----https://mail.example.com/api/mail/demo-uuid-0003----'
        '[{"name": "hatch_sess", "value": "tok--123", "domain": ".muse.ai", "path": "/"}]\n'
    )
    accounts, skipped = parse_accounts_text(sample, "with_cookies.txt")
    assert skipped == 0
    assert len(accounts) == 1
    assert accounts[0].initial_cookies is not None
    assert accounts[0].initial_cookies[0]["name"] == "hatch_sess"
    assert accounts[0].initial_cookies[0]["value"] == "tok--123"
