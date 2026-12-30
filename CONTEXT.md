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
A per-account HTTP endpoint (direct HTML/JSON or SPA `/a/<token>` resolving to `/api/v1/code/<token>?format=json`) queried to inspect mailbox notices before login and to poll for newly arrived 6–8 digit email verification codes.
_Avoid_: Mail API, OTP URL, Code Link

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
