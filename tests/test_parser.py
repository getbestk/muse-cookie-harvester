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
    assert accounts[0].password == ""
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


def test_parse_password_hybrid_labeled_and_delimiters():
    sample = """
账号：hybrid1@example.com----密码：Muse#123456aA!----备用验证码网址(仅二次校验备用)：https://mail.example.com/a/hybrid1@example.com----【登录必看教程：略】
pwd_dash@example.com----PassWord#99!
pwd_colon@example.com:ColonPass#88!
pwd_pipe@example.com|PipePass#77!
pwd_tab@example.com\tTabPass#66!\thttps://mail.example.com/a/pwd_tab@example.com
rev_hybrid@example.com----https://mail.example.com/a/rev_hybrid@example.com----RevPass#55!
support@example.com----购买须知请先看教程不要当密码
notice@example.com----this has spaces so not password
"""
    accounts, skipped = parse_accounts_text(sample, "mixed.txt")
    assert skipped == 2
    assert len(accounts) == 6

    by_email = {a.email: a for a in accounts}
    assert by_email["hybrid1@example.com"].password == "Muse#123456aA!"
    assert by_email["hybrid1@example.com"].mail_url == "https://mail.example.com/a/hybrid1@example.com"

    assert by_email["pwd_dash@example.com"].password == "PassWord#99!"
    assert by_email["pwd_dash@example.com"].mail_url == ""

    assert by_email["pwd_colon@example.com"].password == "ColonPass#88!"
    assert by_email["pwd_pipe@example.com"].password == "PipePass#77!"

    assert by_email["pwd_tab@example.com"].password == "TabPass#66!"
    assert by_email["pwd_tab@example.com"].mail_url == "https://mail.example.com/a/pwd_tab@example.com"

    assert by_email["rev_hybrid@example.com"].password == "RevPass#55!"
    assert by_email["rev_hybrid@example.com"].mail_url == "https://mail.example.com/a/rev_hybrid@example.com"


def test_parse_reimport_failed_txt_ignores_status_and_reason():
    sample = """
mail_only@example.com----https://mail.example.com/1----need_verify----captcha
pwd_only@example.com----MySecret#123----wrong_password----Incorrect password
both@example.com----MySecret#456----https://mail.example.com/2----mail_timeout----timeout_75s
"""
    accounts, skipped = parse_accounts_text(sample, "failed.txt")
    assert skipped == 0
    assert len(accounts) == 3

    assert accounts[0].mail_url == "https://mail.example.com/1"
    assert accounts[0].password == ""

    assert accounts[1].mail_url == ""
    assert accounts[1].password == "MySecret#123"

    assert accounts[2].mail_url == "https://mail.example.com/2"
    assert accounts[2].password == "MySecret#456"
