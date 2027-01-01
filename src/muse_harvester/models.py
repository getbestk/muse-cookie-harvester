from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class AccountStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    NEED_VERIFY = "need_verify"
    NEED_2FA = "need_2fa"
    WRONG_PASSWORD = "wrong_password"
    INVALID_OR_BANNED = "invalid_or_banned"
    MAIL_TIMEOUT = "mail_timeout"
    PROXY_ERROR = "proxy_error"
    UNKNOWN_ERROR = "unknown_error"


RISK_STATUSES = {
    AccountStatus.NEED_VERIFY,
    AccountStatus.INVALID_OR_BANNED,
}

RETRYABLE_STATUSES = {
    AccountStatus.PENDING,
    AccountStatus.MAIL_TIMEOUT,
    AccountStatus.PROXY_ERROR,
    AccountStatus.UNKNOWN_ERROR,
}


class ParsedAccount(BaseModel):
    email: str
    mail_url: str = ""
    password: str = ""
    initial_cookies: list[dict[str, Any]] | None = None
    source_file: str = ""
    raw_line: str = ""


class AccountRecord(BaseModel):
    id: int
    email: str
    mail_url: str = ""
    password: str = ""
    status: AccountStatus = AccountStatus.PENDING
    reason: str = ""
    source_file: str = ""
    cookies_json: str = ""
    hatch_sess: str = ""
    cookie_header: str = ""
    cookie_valid: int | None = None  # None=unchecked, 1=valid, 0=invalid
    last_checked_at: str | None = None
    last_proxy_node: str = ""
    screenshot_path: str = ""
    attempts: int = 0
    created_at: str = ""
    updated_at: str = ""


class ImportRequest(BaseModel):
    text: str
    source_name: str = "pasted.txt"
    import_existing_cookies: bool = False


class StartBatchRequest(BaseModel):
    account_ids: list[int] | None = None
    statuses: list[AccountStatus] = Field(default_factory=lambda: [AccountStatus.PENDING])
    limit: int | None = None


class RetryRequest(BaseModel):
    account_ids: list[int] | None = None
    statuses: list[AccountStatus] | None = None


class ValidateCookiesRequest(BaseModel):
    account_ids: list[int] | None = None
    requeue_invalid: bool = False


class PushMuse2ApiRequest(BaseModel):
    account_ids: list[int] | None = None
    gateway_url: str | None = None
    admin_key: str | None = None
    valid_only: bool = True


class ProxyToggleRequest(BaseModel):
    enabled: bool


class SettingsUpdateRequest(BaseModel):
    settings: dict[str, Any]


class MailTestRequest(BaseModel):
    mail_url: str
    email: str = ""
    allow_browser: bool = True
    use_proxy_fallback: bool = True
