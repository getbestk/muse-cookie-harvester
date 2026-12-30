# ADR-0001: Hybrid Credentials, Adaptive Password Login, and SPA Mailbox Links

- **Status**: Accepted
- **Date**: 2026-12-31

## Context

Previously, `muse-cookie-harvester` assumed every imported **Account** carried a mandatory direct-HTML **Mailbox Link** (`email----mail_url`) and logged in exclusively via email OTP. New account batches introduced three changes:

1. Accounts may be supplied as password-only (`email----password`, `email:password`, `email|password`), mailbox-only (`email----mail_url`), or **Hybrid Credentials** (`账号：...----密码：...----备用验证码网址(...)：https://...----【tutorial】`).
2. `muse.ai` typically shows the email OTP screen first after email submission, exposing an `Enter password instead` toggle for password login; password login can succeed directly or trigger a secondary 6–8 digit email verification challenge (or an `Add card` prompt).
3. Newer **Mailbox Link** providers serve an HTML SPA at `/a/<token>` whose verification code is fetched client-side from `/api/v1/code/<token>?format=json` and may return 6–8 digit codes or explicit `invalid` (`mailbox_alias_deleted`) states.

## Decisions

1. **Unified Optional Credentials with Smart Merge**:
   - Store `mail_url` and `password` as independent nullable/empty-default columns on `accounts` (migrated automatically on startup via `ALTER TABLE` if missing).
   - Require at least one of `mail_url` or `password` on import; strip common Chinese/English field prefixes and ignore trailing tutorial blocks or status columns so exported failure lists can be re-imported directly.
   - Re-importing an existing email merges non-empty credentials in place. If credentials change and the Account is not `success`, reset its status to `pending`; if already `success`, silently enrich credentials without disturbing valid **Session Cookies**.

2. **Configurable Adaptive Login (`password_first` Default)**:
   - Add setting `hybrid_login_preference` (`password_first` | `mail_first`, default `password_first`).
   - When an Account has a Password and preference is `password_first` (or it has no Mailbox Link), click `Enter password instead` if `muse.ai` initially presents the OTP prompt.
   - If password submission triggers a secondary email code prompt and a Mailbox Link is present, automatically poll for the 6–8 digit code using the pre-login mailbox baseline; if no Mailbox Link is present, mark as `need_verify` without counting as a **Risk Event**.
   - Detect `Add card` prompts and skip them as `need_verify` without touching payment flows.

3. **Separate `wrong_password` Status Isolated from Risk Breakers**:
   - Introduce `AccountStatus.WRONG_PASSWORD` (`wrong_password`), excluded from `RISK_STATUSES`, per-node cooldown, and the global circuit breaker.
   - Narrow `need_2fa` strictly to authenticator/SMS/recovery-code two-factor prompts.

4. **Local-Only Secret Hygiene**:
   - Passwords are stored only in the git-ignored local SQLite DB, omitted from `/api/accounts` list payloads (replaced by `has_password`, `has_mail_url`, `credential_type`), never written to event logs or error reasons, and revealed only on explicit operator request in the Account Details modal.
   - `failed_txt` exports dynamic columns matching each Account's credentials so the file remains backward-compatible and re-importable.

5. **Generic SPA Mailbox Auto-Detection**:
   - `MailClient` automatically resolves `/a/<token>` (or SPA HTML referencing `/api/v1/code/`) to `/api/v1/code/<urlencoded_token>?format=json`, caches the resolved endpoint per URL, supports 6–8 digit codes, and stops polling immediately when the provider reports an `invalid` mailbox.

## Consequences

- Existing SQLite databases upgrade transparently on next startup without data loss.
- Operators can mix password-only, mailbox-only, and hybrid accounts in a single import and switch priority per batch in Settings.
- Bad passwords never poison healthy **Proxy Nodes** or trip the global circuit breaker.
