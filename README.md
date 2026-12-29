# Muse Cookie Harvester

[English](./README.md) | [简体中文](./README_CN.md)

[![CI](https://img.shields.io/badge/CI-pytest%20%2B%20ruff-blue)](./.github/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)

A local, risk-aware batch email-OTP login & session cookie harvester for **Meta Muse (`https://muse.ai/`)** with multi-node **Mihomo** sidecar proxy isolation, **Patchright** anti-detect browser automation, two-level risk circuit breaking, and a bilingual (**EN / 中文**) local Web console.

> [!WARNING]
> **Disclaimer & Compliance Notice**
> - This project is intended **strictly for personal account backup, self-hosted automation research, and educational use** on accounts you legitimately own and control.
> - It does **not** include any CAPTCHA solver, anti-bot bypass, or verification evasion mechanism. When an account triggers verification or restrictions, it is automatically marked and skipped (with optional manual headed login by the owner).
> - Users are solely responsible for complying with Meta / Muse Terms of Service and applicable laws. Use conservative rate limits and do not abuse third-party services.

---

## Key Features

- **Isolated Multi-Node Proxy Pool (Mihomo Sidecar)**
  - Upload any Clash / Mihomo subscription `.yaml` in the Web UI (or auto-detect common FlClash / Clash Verge local profiles) — spawns an isolated lightweight `mihomo` sidecar mapping **1 dedicated local port per node**, without interfering with your system proxy.
  - Supports **2–3 concurrent browser windows** where each worker holds an **exclusive exit node lease** (never sharing the same exit IP concurrently).
  - Automatically matches browser timezone & locale to the node's region, filters subscription info rows & optional HK nodes, and also supports fixed local proxy or custom proxy lists (`ip:port:user:pass`, `socks5://...`).
  - Cross-platform (`Windows / macOS / Linux`) with one-click `mihomo` downloader (`python -m muse_harvester.download_mihomo` or button in UI).
- **Anti-Detect Login & Fresh OTP Polling**
  - Powered by [Patchright](https://github.com/Kaliiiiiiiiii-Vinyzu/patchright-python) with isolated fresh browser contexts per account and human-like typing cadence.
  - Captures a mailbox baseline **before** requesting a login code so stale OTP codes are never reused. Supports XMmail HTML endpoints and generic JSON mail APIs.
  - Optional pre-login mailbox check: detects Meta human-verification / 30-day suspension notices before even opening a browser, preserving proxy IP reputation.
- **Categorized Failure Tracking, Two-Level Circuit Breaker & Human Assist**
  - Classifies accounts into `success`, `need_verify`, `need_2fa`, `invalid_or_banned`, `mail_timeout`, `proxy_error`, and `unknown_error` — automatically saving failure screenshots for inspection.
  - **Auto-retry & Circuit Breaker**: automatically switches nodes on proxy/network errors; cools down individual nodes after consecutive risk hits; pauses the whole batch when cross-node risk hits exceed the global threshold.
  - **Headed Human-Assist Mode**: click **Assist** on any `need_verify` account to pop open a headed browser window, complete verification yourself, and let the tool automatically harvest & save the cookies.
- **Cookie Validation, Multi-Format Export & `muse2api` Integration**
  - Batch-validates stored cookies against `GET https://muse.ai/api/session` and optionally requeues expired accounts.
  - Exports `muse2api` batch format (`email | hatch_sess=...`), Cookie Header lines, full JSON (`raw_cookies` + core cookie dict), and categorized failed account lists — or pushes directly to a `muse2api` Admin API (`POST /admin/accounts`).
- **SQLite Persistence & Local Data Privacy**
  - Deduplicates across multiple `.txt` imports by email, supports pause/resume/checkpoint recovery, and stores all runtime state (`data/` & `bin/`) inside `.gitignore`-excluded directories.

---

## Web Console Preview

![Dashboard Overview](./docs/images/dashboard.png)

![Proxy Pool & Latency Test](./docs/images/proxies.png)

---

## Quick Start

### Prerequisites
- Python **3.12+** and [uv](https://docs.astral.sh/uv/)
- Google Chrome, Microsoft Edge, or Patchright Chromium (`uv run patchright install chromium`)

### 1. Clone & Install
```bash
git clone https://github.com/getbestk/muse-cookie-harvester.git
cd muse-cookie-harvester
uv sync
```

### 2. Download Mihomo Sidecar Binary (for Multi-Node Mode)
```bash
uv run python -m muse_harvester.download_mihomo
```
*(You can also click **Download Mihomo** directly inside the Web UI's Proxy Pool tab, or skip this step if using a fixed proxy or custom proxy list.)*

### 3. Launch the Local Web Console
```bash
uv run python run.py
```
Open `http://127.0.0.1:8765` in your browser (use `--host`, `--port`, `--no-browser`, or `--demo` to run in isolated demo mode with synthetic data for previews/screen recording).

---

## Account Input Format

See [examples/accounts.example.txt](./examples/accounts.example.txt). Each line uses two or more dashes (`----`) as delimiter; blank lines and comment/tutorial lines are ignored automatically:

```text
user1@example.com----https://mail.example.com/api/mail/demo-uuid-0001
user2@example.org----https://mail.example.com/api/mail/demo-uuid-0002
# Optional 3rd column with existing cookie JSON (can be imported for validation first):
user3@example.net----https://mail.example.com/api/mail/demo-uuid-0003----[{"name":"hatch_sess","value":"...","domain":".muse.ai"}]
```

### Supported Mail API Formats
- **XMmail HTML** pages containing `.mail-subject`, `.meta-value` timestamp, and `.mail-content`
- **Generic JSON** responses returning `{subject, date/time, text/body/html, code}` (or wrapped under `data` / `messages` / `mails` / `items`)

---

## Development & Testing

```bash
uv sync --dev
uv run ruff check src tests
uv run pytest -v
```

---

## Project Layout

```text
muse-cookie-harvester/
├── run.py                          # Entry point for local Web console
├── examples/accounts.example.txt   # Sample input format
├── src/muse_harvester/
│   ├── config.py                   # Cross-platform paths & default settings
│   ├── db.py                       # Async SQLite persistence (WAL mode)
│   ├── parser.py                   # Flexible account & cookie parser
│   ├── mail_client.py              # Baseline-aware OTP poller (HTML + JSON)
│   ├── proxy_manager.py            # Mihomo sidecar, multi-port pool & cooldowns
│   ├── download_mihomo.py          # Cross-platform MetaCubeX/mihomo installer
│   ├── browser_worker.py           # Patchright login, classifier, human-assist & validator
│   ├── orchestrator.py             # Concurrent scheduler, SSE bus & circuit breaker
│   ├── exporter.py                 # Multi-format exporters & muse2api Admin API pusher
│   ├── server.py                   # FastAPI REST + SSE backend
│   └── static/                     # Bilingual (EN/ZH) single-page Web console
└── tests/                          # Pytest unit & API integration suite
```

## License

[MIT](./LICENSE)
