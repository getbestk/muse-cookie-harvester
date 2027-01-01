# Muse Cookie Harvester

[English](./README.md) | [简体中文](./README_CN.md)

[![CI](https://img.shields.io/badge/CI-pytest%20%2B%20ruff-blue)](./.github/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)

A local, risk-aware batch login (**password / email OTP / hybrid credentials**) & session cookie harvester for **Meta Muse (`https://muse.ai/`)** with multi-node **Mihomo** sidecar proxy isolation, **Patchright** anti-detect browser automation, two-level risk circuit breaking, and a bilingual (**EN / 中文**) local Web console.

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
- **Anti-Detect Adaptive Login (Password + Email OTP + Hybrid + Email 2FA)**
  - Powered by [Patchright](https://github.com/Kaliiiiiiiiii-Vinyzu/patchright-python) with isolated fresh browser contexts per account and human-like typing cadence.
  - Supports **mail-only**, **password-only**, and **hybrid (password + backup mailbox link)** accounts with an instant-save **Mode: Password First / Mail OTP First** switcher right in the main toolbar; automatically switches via `Use password instead` / `Try another way -> Email` when prompted, resolves secondary 6–8 digit email challenges, and performs up to one `Resend code` retry on expired/incorrect codes.
- **Tiered Universal Mailbox Resolver (Auto-Compatible with Unknown Sites)**
  - **L1 Fast HTTP**: built-in support for XMmail HTML, generic JSON APIs, SPA `/a/<token>` viewers (`/api/v1/code/<token>?format=json`), and `tempmail.plus`, with direct-first networking and automatic proxy fallback.
  - **L2 On-Demand Browser Rendering & XHR Sniffing**: automatically opens unknown JS SPA mailbox sites in headless Patchright, sniffing JSON XHR responses and rendered DOM while immediately halting on any **Mailbox Gate** (CAPTCHA/Turnstile/password wall) without bypassing.
  - **L3 Learned Domain Rules**: generalizes verified XHR URLs into `{email}`/`{token}` templates persisted in local SQLite (auto-invalidating if a provider changes), plus a **🧪 Test Mailbox** modal in the Web UI to test new links and manage learned rules.
  - Optional pre-login mailbox check: detects Meta human-verification / 30-day suspension notices or invalid mailbox aliases before opening a browser, preserving proxy IP reputation.
- **Categorized Failure Tracking, Two-Level Circuit Breaker & Human Assist**
  - Classifies accounts into `success`, `need_verify`, `need_2fa`, `wrong_password`, `invalid_or_banned`, `mail_timeout`, `proxy_error`, and `unknown_error` — saving failure screenshots, flagging `Add card` and post-login Meta Checkpoints (`checkpoint_required`) as `need_verify`, and flagging `vm_state=DISABLED` as `invalid_or_banned`.
  - **Auto-retry & Circuit Breaker**: automatically switches nodes on proxy/network errors; cools down individual nodes after consecutive risk hits; pauses the whole batch when cross-node risk hits exceed the global threshold (`wrong_password`, `need_2fa`, and account bans never trip risk breakers).
  - **Headed Human-Assist Mode**: click **Assist** on any `need_verify` account to open a headed browser window (auto-prefilling email and password, keeping the window open through Meta Checkpoints until `/api/session` confirms an active assigned workspace) and automatically harvest full cookies.
- **Strict Cookie Validation, Valid-Only / Selected Export & `muse2api` Integration**
  - Strictly validates stored cookies against `GET https://muse.ai/api/session` (rejecting `checkpoint_required`, `unavailable`, and `vm_state=DISABLED`) and optionally requeues expired accounts.
  - Exports and `muse2api` pushes **default strictly to `success` + valid (`cookie_valid=1`) accounts** and support **checked/selected account export & push** from both the Accounts tab and Export tab; exports `muse2api` batch format (`email | hatch_sess=...`), Cookie Header lines, full JSON, and re-importable dynamic failed-account lists.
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

See [examples/accounts.example.txt](./examples/accounts.example.txt). Supports `----` (2+ dashes), `:`, `|`, and Tab delimiters, labeled Chinese/English fields, and trailing tutorial blocks; re-importing an existing email smart-merges missing credentials:

```text
user1@example.com----https://mail.example.com/api/mail/demo-uuid-0001
user2@example.org----MyPass#2026!
user2b@example.org:MyPass#2026!
账号：user3@example.net----密码：MyPass#2026!----备用验证码网址(仅二次校验备用)：https://mail.example.com/a/user3@example.net
# Optional existing cookie JSON (can be imported for validation first):
user4@example.net----https://mail.example.com/api/mail/demo-uuid-0004----[{"name":"hatch_sess","value":"...","domain":".muse.ai"}]
```

### Supported Mail API Formats
- **XMmail HTML** pages containing `.mail-subject`, `.meta-value` timestamp, and `.mail-content`
- **SPA Mailbox Viewers** (`/a/<token>`) auto-resolved to `/api/v1/code/<token>?format=json` (6–8 digit codes & invalid-alias detection)
- **`tempmail.plus`** (`https://tempmail.plus/en/?<email>`, `?email=...&epin=...`, `#!<email>`) via `/api/mails` + detail fetch
- **Generic JSON** responses returning `{subject, date/time/received_at, text/body/html, code}` (or wrapped under `mail_list` / `data` / `messages` / `mails` / `items`)
- **Unknown JS SPA Mailbox Sites** via automatic **L2 Headless Browser + XHR Sniffing** and persisted **L3 Learned Endpoint Rules** (halting safely on any CAPTCHA/auth **Mailbox Gate**)

---

## Architecture & Docs

- Domain glossary: [CONTEXT.md](./CONTEXT.md)
- Architecture Decision Records:
  - [ADR-0001: Hybrid Credentials & Adaptive Login](./docs/adr/0001-hybrid-credentials-and-adaptive-login.md)
  - [ADR-0002: Email Challenges vs External 2FA & OTP Retry](./docs/adr/0002-email-challenge-vs-external-2fa.md)
  - [ADR-0003: Tiered Universal Mailbox Resolver](./docs/adr/0003-tiered-universal-mailbox-resolver.md)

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
