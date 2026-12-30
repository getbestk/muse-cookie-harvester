from muse_harvester.download_mihomo import select_release_asset
from muse_harvester.exporter import (
    export_cookie_header_txt,
    export_failed_txt,
    export_full_json,
    export_muse2api_batch_txt,
)
from muse_harvester.proxy_manager import detect_region, is_hk_node, is_info_node, parse_custom_proxy_line


def test_select_mihomo_release_asset():
    assets = [
        {"name": "mihomo-windows-amd64-v1.19.0.zip", "browser_download_url": "https://example.com/1"},
        {"name": "mihomo-windows-amd64-compatible-v1.19.0.zip", "browser_download_url": "https://example.com/2"},
        {"name": "mihomo-darwin-arm64-v1.19.0.gz", "browser_download_url": "https://example.com/3"},
        {"name": "mihomo-linux-amd64-compatible-v1.19.0.gz", "browser_download_url": "https://example.com/4"},
    ]
    assert select_release_asset(assets, "windows", "amd64", ".zip")["name"].endswith("compatible-v1.19.0.zip")
    assert select_release_asset(assets, "darwin", "arm64", ".gz")["name"].startswith("mihomo-darwin-arm64")
    assert select_release_asset(assets, "linux", "amd64", ".gz")["name"].endswith("compatible-v1.19.0.gz")


def test_proxy_helpers():
    assert is_info_node("剩余流量：86.26 GB") is True
    assert is_info_node("🇺🇸USA-美国1") is False
    assert is_hk_node("🇭🇰HK-香港1") is True
    assert is_hk_node("🇯🇵Japan-日本1") is False
    assert detect_region("🇺🇸USA-美国1")[0] == "US"
    assert detect_region("🇯🇵Japan-日本1")[1] == "Asia/Tokyo"
    assert parse_custom_proxy_line("1.2.3.4:8080:alice:secret") == "http://alice:secret@1.2.3.4:8080"
    assert parse_custom_proxy_line("socks5://127.0.0.1:1080") == "socks5://127.0.0.1:1080"


def test_exporters():
    accounts = [
        {
            "email": "a@example.com",
            "mail_url": "http://mail/1",
            "status": "success",
            "reason": "",
            "hatch_sess": "sess123",
            "cookie_header": "hatch_sess=sess123; hatch_vml=vml456",
            "cookies_json": '[{"name":"hatch_sess","value":"sess123","domain":".muse.ai"},{"name":"hatch_vml","value":"vml456","domain":".muse.ai"}]',
            "cookie_valid": 1,
            "updated_at": "2026-12-29 12:00:00",
        },
        {
            "email": "b@example.com",
            "mail_url": "http://mail/2",
            "password": "",
            "status": "need_verify",
            "reason": "captcha required",
            "hatch_sess": "",
            "cookie_header": "",
            "cookies_json": "",
        },
        {
            "email": "c@example.com",
            "mail_url": "",
            "password": "PassWord#123",
            "status": "wrong_password",
            "reason": "Incorrect password",
            "hatch_sess": "",
            "cookie_header": "",
            "cookies_json": "",
        },
        {
            "email": "d@example.com",
            "mail_url": "http://mail/4",
            "password": "Hybrid#456",
            "status": "mail_timeout",
            "reason": "timeout",
            "hatch_sess": "",
            "cookie_header": "",
            "cookies_json": "",
        },
    ]
    m2a = export_muse2api_batch_txt(accounts)
    assert "a@example.com | hatch_sess=sess123; hatch_vml=vml456" in m2a
    assert "b@example.com" not in m2a

    hdr = export_cookie_header_txt(accounts)
    assert "a@example.com----hatch_sess=sess123" in hdr

    failed = export_failed_txt(accounts)
    assert "b@example.com----http://mail/2----need_verify----captcha required" in failed
    assert "c@example.com----PassWord#123----wrong_password----Incorrect password" in failed
    assert "d@example.com----Hybrid#456----http://mail/4----mail_timeout----timeout" in failed
    assert "a@example.com" not in failed

    js = export_full_json(accounts)
    assert '"hatch_sess": "sess123"' in js
