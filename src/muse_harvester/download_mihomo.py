"""Cross-platform downloader for the official MetaCubeX/mihomo binary.

Usage:
    uv run python -m muse_harvester.download_mihomo
"""

from __future__ import annotations

import asyncio
import gzip
import io
import os
import platform
import stat
import sys
import zipfile
from pathlib import Path
from typing import Any

import httpx

from .config import BIN_DIR, MIHOMO_BINARY

GITHUB_RELEASES_API = "https://api.github.com/repos/MetaCubeX/mihomo/releases/latest"


def detect_platform_asset_hints() -> tuple[str, str, str]:
    """Return `(os_tag, arch_tag, ext)` matching MetaCubeX/mihomo release asset names."""
    if os.name == "nt":
        os_tag = "windows"
        ext = ".zip"
    elif sys.platform == "darwin":
        os_tag = "darwin"
        ext = ".gz"
    else:
        os_tag = "linux"
        ext = ".gz"

    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        arch_tag = "amd64"
    elif machine in ("aarch64", "arm64"):
        arch_tag = "arm64"
    else:
        arch_tag = "amd64"
    return os_tag, arch_tag, ext


def select_release_asset(assets: list[dict[str, Any]], os_tag: str, arch_tag: str, ext: str) -> dict[str, Any]:
    """Pick the most compatible mihomo release asset for the current OS/arch."""
    prefix = f"mihomo-{os_tag}-{arch_tag}"
    candidates = [a for a in assets if a.get("name", "").startswith(prefix) and a.get("name", "").endswith(ext)]

    # Prefer `-compatible` for widest x86_64 CPU support, then base build without -v2/-v3/-go suffixes
    for a in candidates:
        if "-compatible-" in a["name"]:
            return a
    for a in candidates:
        rest = a["name"][len(prefix) :]
        if rest.startswith("-v"):
            return a
    if candidates:
        return candidates[0]
    raise RuntimeError(f"No matching mihomo release asset found for {os_tag}/{arch_tag} ({ext})")


async def download_mihomo(target_path: Path = MIHOMO_BINARY, proxy_url: str | None = None) -> dict[str, Any]:
    """Download and extract the latest official mihomo binary to `target_path`."""
    os_tag, arch_tag, ext = detect_platform_asset_hints()
    headers = {"User-Agent": "muse-cookie-harvester"}

    client_kwargs: dict[str, Any] = {"timeout": 60.0, "follow_redirects": True}
    if proxy_url:
        client_kwargs["proxy"] = proxy_url
        client_kwargs["trust_env"] = False

    async with httpx.AsyncClient(**client_kwargs) as client:
        rel_resp = await client.get(GITHUB_RELEASES_API, headers=headers)
        rel_resp.raise_for_status()
        release = rel_resp.json()
        tag = str(release.get("tag_name") or "unknown")
        asset = select_release_asset(release.get("assets") or [], os_tag, arch_tag, ext)

        dl_resp = await client.get(asset["browser_download_url"], headers=headers)
        dl_resp.raise_for_status()
        raw = dl_resp.content

    BIN_DIR.mkdir(parents=True, exist_ok=True)
    target_path.parent.mkdir(parents=True, exist_ok=True)

    if ext == ".zip":
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            exe_names = [n for n in zf.namelist() if n.lower().endswith(".exe")]
            if not exe_names:
                raise RuntimeError("Downloaded zip archive does not contain an .exe binary")
            target_path.write_bytes(zf.read(exe_names[0]))
    else:
        binary_bytes = gzip.decompress(raw)
        target_path.write_bytes(binary_bytes)
        mode = target_path.stat().st_mode
        target_path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    return {
        "ok": True,
        "version": tag,
        "asset": asset["name"],
        "path": str(target_path),
    }


def main() -> None:
    print("[muse-cookie-harvester] Downloading latest MetaCubeX/mihomo binary...")
    result = asyncio.run(download_mihomo())
    print(f"[OK] Installed {result['asset']} ({result['version']}) -> {result['path']}")


if __name__ == "__main__":
    main()
