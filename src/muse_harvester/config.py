from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
SCREENSHOTS_DIR = DATA_DIR / "screenshots"
LOGS_DIR = DATA_DIR / "logs"
MIHOMO_DIR = DATA_DIR / "mihomo"
UPLOADED_CLASH_YAML = MIHOMO_DIR / "uploaded_profile.yaml"
DB_PATH = DATA_DIR / "muse_harvester.db"
BIN_DIR = PROJECT_ROOT / "bin"
MIHOMO_BINARY_NAME = "mihomo.exe" if os.name == "nt" else "mihomo"
MIHOMO_BINARY = BIN_DIR / MIHOMO_BINARY_NAME

DEFAULT_MUSE_URL = "https://muse.ai/"

CORE_COOKIE_NAMES = (
    "hatch_sess",
    "hatch_vml",
    "hatch_native_auth_device",
    "hatch_gw",
    "__Host-hatch_one_tap",
)


def get_default_clash_profile_dirs() -> list[Path]:
    """Return common local Clash/FlClash/Clash Verge profile directories per OS."""
    home = Path.home()
    dirs: list[Path] = []
    if os.name == "nt":
        appdata = Path(os.environ.get("APPDATA", str(home / "AppData" / "Roaming")))
        dirs.extend(
            [
                appdata / "com.follow" / "clash" / "profiles",
                appdata / "io.github.clash-verge-rev.clash-verge-rev" / "profiles",
                appdata / "clash-verge" / "profiles",
                home / ".config" / "mihomo",
            ]
        )
    elif sys.platform == "darwin":
        app_support = home / "Library" / "Application Support"
        dirs.extend(
            [
                app_support / "com.follow.clash" / "profiles",
                app_support / "io.github.clash-verge-rev.clash-verge-rev" / "profiles",
                home / ".config" / "clash" / "profiles",
                home / ".config" / "mihomo",
            ]
        )
    else:
        xdg = Path(os.environ.get("XDG_CONFIG_HOME", str(home / ".config")))
        dirs.extend(
            [
                xdg / "com.follow.clash" / "profiles",
                xdg / "clash-verge" / "profiles",
                xdg / "mihomo",
                xdg / "clash" / "profiles",
            ]
        )
    return dirs


# Default settings stored in SQLite and editable via Web console
DEFAULT_SETTINGS: dict = {
    "concurrency": 2,
    "delay_min_sec": 20,
    "delay_max_sec": 60,
    "headless": False,
    "browser_channel": "chrome",  # chrome | msedge | chromium
    "mail_poll_timeout_sec": 75,
    "mail_poll_interval_sec": 3,
    "proxy_retry_max": 2,
    "node_risk_threshold": 2,
    "node_cooldown_sec": 600,
    "global_risk_threshold": 4,
    "skip_suspended_mail_precheck": True,
    "hybrid_login_preference": "password_first",  # password_first | mail_first
    "exclude_hk_nodes": True,
    "mihomo_base_port": 21100,
    "proxy_mode": "flclash_mihomo",  # flclash_mihomo | fixed | custom_list
    "flclash_profile_path": "",
    "fixed_proxy_url": "http://127.0.0.1:7890",
    "custom_proxies_text": "",
    "muse2api_url": "",
    "muse2api_admin_key": "",
}


def ensure_dirs() -> None:
    for d in (DATA_DIR, SCREENSHOTS_DIR, LOGS_DIR, MIHOMO_DIR, BIN_DIR):
        d.mkdir(parents=True, exist_ok=True)
