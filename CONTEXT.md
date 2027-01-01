# Muse Cookie Harvester

A local workbench for harvesting, validating, and delivering Meta Muse (`muse.ai`) browser session cookies across isolated proxy nodes while avoiding automated risk escalation.

## Language

### Accounts & Credentials

**Account**:
A Meta Muse identity addressed by a unique email, tracked from import through login, cookie validation, and export.
_Avoid_: User, Login, Entry

**Credential**:
The authentication material supplied for an Account: a Mailbox Link, a Password, or both (a Hybrid Credential).
_Avoid_: Secret, Auth Info, Account Line

**Mailbox Link**:
A per-account HTTP endpoint (direct HTML/JSON, SPA, or third-party temporary mailbox viewer) queried to inspect mailbox notices before login and to poll for newly arrived 6–8 digit email verification codes.
_Avoid_: Mail API, OTP URL, Code Link

**Mailbox Resolver**:
The tiered resolution pipeline that reads a Mailbox Link via fast HTTP first, falls back to headless browser rendering and XHR sniffing for unknown SPA sites, and reuses learned JSON endpoints.
_Avoid_: Mail Scraper, Mail Plugin

**Learned Endpoint Rule**:
A locally persisted domain-level URL template discovered via XHR sniffing so subsequent polls for the same mailbox provider run over fast HTTP without launching a browser.
_Avoid_: Cached API, Site Hack

**Mailbox Gate**:
A CAPTCHA, Turnstile, or authentication wall presented by the mailbox provider itself that stops automated polling immediately without attempting any bypass.
_Avoid_: Mail Error, Mail Captcha

**Password**:
A static login secret associated with an Account, stored locally for login and re-harvesting but masked in routine operator views and omitted from logs.
_Avoid_: Pass, Pwd

**Session Cookie**:
The authenticated `muse.ai` cookie bundle anchored by `hatch_sess` that represents an active Muse session.
_Avoid_: Token, Auth Header

### Authentication & Risk

**Adaptive Login**:
A login flow that uses an Account's available Credential according to the configured hybrid preference (`password_first` by default, or `mail_first`), switching methods via page controls when needed and automatically resolving any subsequent Email Challenge via the Mailbox Link.
_Avoid_: Auto Mode, Fallback Login

**Email Challenge**:
A primary or secondary verification step that `muse.ai` can satisfy with an emailed verification code, either presented directly or reached by switching verification methods.
_Avoid_: Email 2FA, Backup OTP

**External 2FA**:
A two-factor verification prompt that offers no email verification option (such as an authenticator app, SMS, WhatsApp, or recovery code), tracked as `need_2fa` and excluded from Risk Event counters.
_Avoid_: 2FA, Generic 2FA

**Risk Event**:
A platform verification challenge, captcha, or rate-limit block attributed to automation or IP reputation that counts toward per-node cooldown and the global circuit breaker. Credential defects such as Wrong Password or banned accounts are not Risk Events.
_Avoid_: Error, Failure

**Wrong Password**:
A terminal credential defect where `muse.ai` rejects the supplied Password; tracked separately from bans and excluded from Risk Event counters.
_Avoid_: Auth Error, Invalid Account

**Human Assist**:
A visible browser session opened for the operator to resolve manual verification while the harvester monitors for Session Cookies.
_Avoid_: Manual Mode, Bypass

### Proxies & Delivery

**Proxy Node**:
A single upstream proxy route bound to an isolated local port so concurrent workers operate on distinct exit IPs.
_Avoid_: Server, Tunnel, Endpoint

**Cookie Pool**:
A downstream `muse2api` instance that receives harvested Session Cookies via file export or Admin API push.
_Avoid_: Gateway Pool, Upstream
