# Contributing to Muse Cookie Harvester

Thank you for your interest in contributing!

## Guidelines

1. **Compliance & Safety**: Do not submit CAPTCHA solvers, anti-bot bypasses, or credential-stuffing features. Contributions should stay focused on reliable session management, risk-aware rate limiting, proxy adapters, mail API adapters, and UI/UX improvements.
2. **Never commit sensitive data**: Do not commit real account lists, cookies, proxy subscription YAMLs, screenshots containing real emails, or `data/` files.
3. **Code style**: Run `uv run ruff check src tests` and `uv run pytest -v` before opening a pull request.

## Local Development Setup

```bash
uv sync --dev
uv run ruff check src tests
uv run pytest -v
uv run python run.py
```
