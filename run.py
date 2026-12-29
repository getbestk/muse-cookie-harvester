from __future__ import annotations

import argparse
import os
import webbrowser
from threading import Timer

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(description="Muse Cookie Harvester Web Console")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run in isolated DEMO mode with synthetic data & simulated workers (safe for screen recording)",
    )
    args = parser.parse_args()

    if args.demo:
        os.environ["MUSE_HARVESTER_DEMO"] = "1"

    url = f"http://{args.host}:{args.port}"
    mode_tag = " [DEMO MODE]" if args.demo else ""
    print(f"[Muse Cookie Harvester]{mode_tag} Starting local console at {url}")
    if not args.no_browser:
        Timer(1.2, lambda: webbrowser.open(url)).start()

    uvicorn.run(
        "muse_harvester.server:app",
        host=args.host,
        port=args.port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
