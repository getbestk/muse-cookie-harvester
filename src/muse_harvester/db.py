from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from .config import CORE_COOKIE_NAMES, DB_PATH, DEFAULT_SETTINGS, ensure_dirs
from .models import AccountStatus, ParsedAccount


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")


def extract_cookie_fields(cookies: list[dict[str, Any]]) -> tuple[str, str, str]:
    """Return `(cookies_json, hatch_sess, cookie_header)` from Playwright/browser cookie list."""
    cookies_json = json.dumps(cookies, ensure_ascii=False)
    # Deduplicate by cookie name (prefer .muse.ai or muse.ai non-empty value)
    by_name: dict[str, str] = {}
    for c in cookies:
        name = str(c.get("name") or "").strip()
        value = str(c.get("value") or "").strip()
        domain = str(c.get("domain") or "").strip()
        if not name or not value:
            continue
        if name not in by_name or "muse.ai" in domain:
            by_name[name] = value

    hatch_sess = by_name.get("hatch_sess", "")
    # Order core cookies first, then any remaining muse.ai cookies
    ordered_parts: list[str] = []
    used: set[str] = set()
    for core in CORE_COOKIE_NAMES:
        if core in by_name:
            ordered_parts.append(f"{core}={by_name[core]}")
            used.add(core)
    for k, v in by_name.items():
        if k not in used:
            ordered_parts.append(f"{k}={v}")
    cookie_header = "; ".join(ordered_parts)
    return cookies_json, hatch_sess, cookie_header


class Database:
    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    async def init(self) -> None:
        ensure_dirs()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(str(self.db_path))
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL;")
        await self._conn.execute("PRAGMA busy_timeout=5000;")

        await self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                mail_url TEXT NOT NULL DEFAULT '',
                password TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                reason TEXT NOT NULL DEFAULT '',
                source_file TEXT NOT NULL DEFAULT '',
                cookies_json TEXT NOT NULL DEFAULT '',
                hatch_sess TEXT NOT NULL DEFAULT '',
                cookie_header TEXT NOT NULL DEFAULT '',
                cookie_valid INTEGER DEFAULT NULL,
                last_checked_at TEXT DEFAULT NULL,
                last_proxy_node TEXT NOT NULL DEFAULT '',
                screenshot_path TEXT NOT NULL DEFAULT '',
                attempts INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS proxy_nodes (
                name TEXT PRIMARY KEY,
                node_type TEXT NOT NULL DEFAULT '',
                region TEXT NOT NULL DEFAULT '',
                local_port INTEGER NOT NULL DEFAULT 0,
                enabled INTEGER NOT NULL DEFAULT 1,
                latency_ms INTEGER DEFAULT NULL,
                risk_hits INTEGER NOT NULL DEFAULT 0,
                cooldown_until TEXT DEFAULT NULL,
                total_used INTEGER NOT NULL DEFAULT 0,
                last_error TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level TEXT NOT NULL DEFAULT 'info',
                account_email TEXT NOT NULL DEFAULT '',
                proxy_node TEXT NOT NULL DEFAULT '',
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS mail_rules (
                host TEXT PRIMARY KEY,
                mode TEXT NOT NULL DEFAULT 'http_template',
                url_template TEXT NOT NULL DEFAULT '',
                sample_url TEXT NOT NULL DEFAULT '',
                fail_count INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );
            """
        )

        # Smoothly migrate older SQLite schemas missing the `password` column
        async with self._conn.execute("PRAGMA table_info(accounts)") as cur:
            cols = {row["name"] for row in await cur.fetchall()}
        if "password" not in cols:
            await self._conn.execute("ALTER TABLE accounts ADD COLUMN password TEXT NOT NULL DEFAULT ''")

        # Reset any stale 'running' rows from an abrupt crash back to 'pending'
        await self._conn.execute(
            "UPDATE accounts SET status = ?, updated_at = ? WHERE status = ?",
            (AccountStatus.PENDING.value, utc_now(), AccountStatus.RUNNING.value),
        )

        # Seed missing settings
        for k, v in DEFAULT_SETTINGS.items():
            await self._conn.execute(
                "INSERT OR IGNORE INTO settings (key, value_json) VALUES (?, ?)",
                (k, json.dumps(v, ensure_ascii=False)),
            )
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        assert self._conn is not None, "Database not initialized"
        return self._conn

    # ---------- Settings ----------

    async def get_settings(self) -> dict[str, Any]:
        result = dict(DEFAULT_SETTINGS)
        async with self.conn.execute("SELECT key, value_json FROM settings") as cur:
            async for row in cur:
                try:
                    result[row["key"]] = json.loads(row["value_json"])
                except json.JSONDecodeError:
                    pass
        return result

    async def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        for k, v in patch.items():
            if k in DEFAULT_SETTINGS:
                await self.conn.execute(
                    "INSERT INTO settings (key, value_json) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                    (k, json.dumps(v, ensure_ascii=False)),
                )
        await self.conn.commit()
        return await self.get_settings()

    # ---------- Accounts ----------

    async def import_accounts(
        self,
        parsed: list[ParsedAccount],
        import_existing_cookies: bool = False,
    ) -> dict[str, int]:
        now = utc_now()
        inserted = 0
        updated = 0
        duplicates = 0
        for acc in parsed:
            cookies_json = ""
            hatch_sess = ""
            cookie_header = ""
            status = AccountStatus.PENDING.value
            reason = ""
            if import_existing_cookies and acc.initial_cookies:
                cookies_json, hatch_sess, cookie_header = extract_cookie_fields(acc.initial_cookies)
                if hatch_sess:
                    status = AccountStatus.SUCCESS.value
                    reason = "从文件导入已有 Cookie（建议复检有效性）"

            async with self.conn.execute(
                "SELECT id, mail_url, password, status, hatch_sess FROM accounts WHERE email = ?",
                (acc.email,),
            ) as cur:
                existing = await cur.fetchone()

            if existing is None:
                await self.conn.execute(
                    """
                    INSERT INTO accounts
                    (email, mail_url, password, status, reason, source_file, cookies_json, hatch_sess, cookie_header, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        acc.email,
                        acc.mail_url,
                        acc.password,
                        status,
                        reason,
                        acc.source_file,
                        cookies_json,
                        hatch_sess,
                        cookie_header,
                        now,
                        now,
                    ),
                )
                inserted += 1
                continue

            # Smart merge on duplicate email: preserve existing non-empty credentials,
            # fill/update with newly supplied non-empty fields.
            old_mail = str(existing["mail_url"] or "")
            old_pwd = str(existing["password"] or "")
            old_status = str(existing["status"] or "")
            new_mail = acc.mail_url or old_mail
            new_pwd = acc.password or old_pwd
            creds_changed = (new_mail != old_mail) or (new_pwd != old_pwd)
            cookies_added = bool(hatch_sess and not existing["hatch_sess"])

            if not creds_changed and not cookies_added:
                duplicates += 1
                continue

            next_status = old_status
            next_reason: str | None = None
            if cookies_added:
                next_status = AccountStatus.SUCCESS.value
                next_reason = reason
            elif creds_changed and old_status not in (AccountStatus.SUCCESS.value, AccountStatus.RUNNING.value):
                next_status = AccountStatus.PENDING.value
                next_reason = ""

            if cookies_added:
                await self.conn.execute(
                    """
                    UPDATE accounts
                    SET mail_url = ?, password = ?, status = ?, reason = ?,
                        cookies_json = ?, hatch_sess = ?, cookie_header = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        new_mail,
                        new_pwd,
                        next_status,
                        next_reason,
                        cookies_json,
                        hatch_sess,
                        cookie_header,
                        now,
                        existing["id"],
                    ),
                )
            elif next_reason is not None:
                await self.conn.execute(
                    """
                    UPDATE accounts
                    SET mail_url = ?, password = ?, status = ?, reason = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_mail, new_pwd, next_status, next_reason, now, existing["id"]),
                )
            else:
                await self.conn.execute(
                    """
                    UPDATE accounts
                    SET mail_url = ?, password = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_mail, new_pwd, now, existing["id"]),
                )
            updated += 1
        await self.conn.commit()
        return {"inserted": inserted, "updated": updated, "duplicates": duplicates}

    async def list_accounts(
        self,
        status: str | None = None,
        search: str | None = None,
        limit: int = 500,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if status and status != "all":
            clauses.append("status = ?")
            params.append(status)
        if search:
            clauses.append("(email LIKE ? OR reason LIKE ? OR source_file LIKE ?)")
            q = f"%{search}%"
            params.extend([q, q, q])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM accounts {where} ORDER BY id ASC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        async with self.conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
            return [dict(r) for r in rows]

    async def get_account(self, account_id: int) -> dict[str, Any] | None:
        async with self.conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None

    async def get_accounts_by_ids(self, account_ids: list[int]) -> list[dict[str, Any]]:
        if not account_ids:
            return []
        placeholders = ",".join("?" for _ in account_ids)
        async with self.conn.execute(
            f"SELECT * FROM accounts WHERE id IN ({placeholders}) ORDER BY id ASC",
            account_ids,
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]

    async def get_accounts_by_statuses(
        self,
        statuses: list[str],
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        if not statuses:
            return []
        placeholders = ",".join("?" for _ in statuses)
        sql = f"SELECT * FROM accounts WHERE status IN ({placeholders}) ORDER BY id ASC"
        params: list[Any] = list(statuses)
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        async with self.conn.execute(sql, params) as cur:
            return [dict(r) for r in await cur.fetchall()]

    async def get_stats(self) -> dict[str, Any]:
        counts: dict[str, int] = {s.value: 0 for s in AccountStatus}
        total = 0
        valid_cookies = 0
        invalid_cookies = 0
        async with self.conn.execute(
            "SELECT status, COUNT(*) as cnt FROM accounts GROUP BY status"
        ) as cur:
            async for row in cur:
                counts[row["status"]] = row["cnt"]
                total += row["cnt"]
        async with self.conn.execute(
            "SELECT cookie_valid, COUNT(*) as cnt FROM accounts WHERE hatch_sess != '' GROUP BY cookie_valid"
        ) as cur:
            async for row in cur:
                if row["cookie_valid"] == 1:
                    valid_cookies = row["cnt"]
                elif row["cookie_valid"] == 0:
                    invalid_cookies = row["cnt"]
        return {
            "total": total,
            "counts": counts,
            "valid_cookies": valid_cookies,
            "invalid_cookies": invalid_cookies,
        }

    async def mark_account_running(self, account_id: int, proxy_node: str) -> None:
        await self.conn.execute(
            """
            UPDATE accounts
            SET status = ?, last_proxy_node = ?, attempts = attempts + 1, updated_at = ?
            WHERE id = ?
            """,
            (AccountStatus.RUNNING.value, proxy_node, utc_now(), account_id),
        )
        await self.conn.commit()

    async def save_account_result(
        self,
        account_id: int,
        status: AccountStatus,
        reason: str = "",
        cookies: list[dict[str, Any]] | None = None,
        screenshot_path: str = "",
        proxy_node: str = "",
        cookie_valid: int | None = None,
    ) -> None:
        now = utc_now()
        if cookies is not None:
            cookies_json, hatch_sess, cookie_header = extract_cookie_fields(cookies)
            await self.conn.execute(
                """
                UPDATE accounts
                SET status = ?, reason = ?, cookies_json = ?, hatch_sess = ?, cookie_header = ?,
                    cookie_valid = ?, last_checked_at = ?, last_proxy_node = COALESCE(NULLIF(?, ''), last_proxy_node),
                    screenshot_path = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    status.value,
                    reason,
                    cookies_json,
                    hatch_sess,
                    cookie_header,
                    cookie_valid,
                    now if cookie_valid is not None else None,
                    proxy_node,
                    screenshot_path,
                    now,
                    account_id,
                ),
            )
        else:
            await self.conn.execute(
                """
                UPDATE accounts
                SET status = ?, reason = ?,
                    last_proxy_node = COALESCE(NULLIF(?, ''), last_proxy_node),
                    screenshot_path = CASE WHEN ? != '' THEN ? ELSE screenshot_path END,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    status.value,
                    reason,
                    proxy_node,
                    screenshot_path,
                    screenshot_path,
                    now,
                    account_id,
                ),
            )
        await self.conn.commit()

    async def update_cookie_validation(
        self,
        account_id: int,
        is_valid: bool,
        reason: str = "",
        requeue_if_invalid: bool = False,
    ) -> None:
        now = utc_now()
        if not is_valid and requeue_if_invalid:
            await self.conn.execute(
                """
                UPDATE accounts
                SET cookie_valid = 0, status = ?, reason = ?, last_checked_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (AccountStatus.PENDING.value, reason or "Cookie 已失效，已重新入队", now, now, account_id),
            )
        else:
            await self.conn.execute(
                """
                UPDATE accounts
                SET cookie_valid = ?, reason = CASE WHEN ? != '' THEN ? ELSE reason END,
                    last_checked_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (1 if is_valid else 0, reason, reason, now, now, account_id),
            )
        await self.conn.commit()

    async def reset_accounts_to_pending(
        self,
        account_ids: list[int] | None = None,
        statuses: list[str] | None = None,
    ) -> int:
        now = utc_now()
        if account_ids:
            placeholders = ",".join("?" for _ in account_ids)
            cur = await self.conn.execute(
                f"UPDATE accounts SET status = ?, reason = '', updated_at = ? WHERE id IN ({placeholders}) AND status != ?",
                [AccountStatus.PENDING.value, now, *account_ids, AccountStatus.RUNNING.value],
            )
        elif statuses:
            placeholders = ",".join("?" for _ in statuses)
            cur = await self.conn.execute(
                f"UPDATE accounts SET status = ?, reason = '', updated_at = ? WHERE status IN ({placeholders})",
                [AccountStatus.PENDING.value, now, *statuses],
            )
        else:
            return 0
        await self.conn.commit()
        return cur.rowcount

    async def delete_accounts(self, account_ids: list[int]) -> int:
        if not account_ids:
            return 0
        placeholders = ",".join("?" for _ in account_ids)
        cur = await self.conn.execute(
            f"DELETE FROM accounts WHERE id IN ({placeholders}) AND status != ?",
            [*account_ids, AccountStatus.RUNNING.value],
        )
        await self.conn.commit()
        return cur.rowcount

    # ---------- Proxy Nodes ----------

    async def upsert_proxy_nodes(self, nodes: list[dict[str, Any]]) -> None:
        now = utc_now()
        names = [n["name"] for n in nodes]
        for n in nodes:
            await self.conn.execute(
                """
                INSERT INTO proxy_nodes (name, node_type, region, local_port, enabled, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    node_type = excluded.node_type,
                    region = excluded.region,
                    local_port = excluded.local_port,
                    updated_at = excluded.updated_at
                """,
                (
                    n["name"],
                    n.get("node_type", ""),
                    n.get("region", ""),
                    n.get("local_port", 0),
                    1 if n.get("enabled", True) else 0,
                    now,
                ),
            )
        if names:
            placeholders = ",".join("?" for _ in names)
            await self.conn.execute(
                f"DELETE FROM proxy_nodes WHERE name NOT IN ({placeholders})",
                names,
            )
        await self.conn.commit()

    async def list_proxy_nodes(self) -> list[dict[str, Any]]:
        async with self.conn.execute("SELECT * FROM proxy_nodes ORDER BY local_port ASC, name ASC") as cur:
            return [dict(r) for r in await cur.fetchall()]

    async def set_proxy_node_enabled(self, name: str, enabled: bool) -> None:
        await self.conn.execute(
            "UPDATE proxy_nodes SET enabled = ?, cooldown_until = NULL, risk_hits = 0, updated_at = ? WHERE name = ?",
            (1 if enabled else 0, utc_now(), name),
        )
        await self.conn.commit()

    async def update_proxy_node_metrics(
        self,
        name: str,
        latency_ms: int | None = None,
        risk_hits: int | None = None,
        cooldown_until: str | None = None,
        clear_cooldown: bool = False,
        inc_used: bool = False,
        last_error: str | None = None,
    ) -> None:
        sets = ["updated_at = ?"]
        params: list[Any] = [utc_now()]
        if latency_ms is not None:
            sets.append("latency_ms = ?")
            params.append(latency_ms)
        if risk_hits is not None:
            sets.append("risk_hits = ?")
            params.append(risk_hits)
        if clear_cooldown:
            sets.append("cooldown_until = NULL")
        elif cooldown_until is not None:
            sets.append("cooldown_until = ?")
            params.append(cooldown_until)
        if inc_used:
            sets.append("total_used = total_used + 1")
        if last_error is not None:
            sets.append("last_error = ?")
            params.append(last_error)
        params.append(name)
        await self.conn.execute(f"UPDATE proxy_nodes SET {', '.join(sets)} WHERE name = ?", params)
        await self.conn.commit()

    # ---------- Events ----------

    async def add_event(
        self,
        message: str,
        level: str = "info",
        account_email: str = "",
        proxy_node: str = "",
    ) -> dict[str, Any]:
        now = utc_now()
        cur = await self.conn.execute(
            "INSERT INTO events (level, account_email, proxy_node, message, created_at) VALUES (?, ?, ?, ?, ?)",
            (level, account_email, proxy_node, message, now),
        )
        # Keep table compact (latest 500 events)
        await self.conn.execute(
            "DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT 500)"
        )
        await self.conn.commit()
        return {
            "id": cur.lastrowid,
            "level": level,
            "account_email": account_email,
            "proxy_node": proxy_node,
            "message": message,
            "created_at": now,
        }

    async def list_events(self, limit: int = 100) -> list[dict[str, Any]]:
        async with self.conn.execute(
            "SELECT * FROM events ORDER BY id DESC LIMIT ?",
            (limit,),
        ) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
            rows.reverse()
            return rows

    # ---------- Learned Mail Endpoint Rules ----------

    async def get_mail_rule(self, host: str) -> dict[str, Any] | None:
        key = host.strip().lower()
        if not key:
            return None
        async with self.conn.execute("SELECT * FROM mail_rules WHERE host = ?", (key,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None

    async def list_mail_rules(self) -> list[dict[str, Any]]:
        async with self.conn.execute("SELECT * FROM mail_rules ORDER BY updated_at DESC") as cur:
            return [dict(r) for r in await cur.fetchall()]

    async def upsert_mail_rule(
        self,
        host: str,
        mode: str,
        url_template: str = "",
        sample_url: str = "",
    ) -> dict[str, Any]:
        key = host.strip().lower()
        now = utc_now()
        await self.conn.execute(
            """
            INSERT INTO mail_rules (host, mode, url_template, sample_url, fail_count, updated_at)
            VALUES (?, ?, ?, ?, 0, ?)
            ON CONFLICT(host) DO UPDATE SET
                mode = excluded.mode,
                url_template = excluded.url_template,
                sample_url = excluded.sample_url,
                fail_count = 0,
                updated_at = excluded.updated_at
            """,
            (key, mode, url_template, sample_url, now),
        )
        await self.conn.commit()
        return {
            "host": key,
            "mode": mode,
            "url_template": url_template,
            "sample_url": sample_url,
            "fail_count": 0,
            "updated_at": now,
        }

    async def record_mail_rule_failure(self, host: str, max_failures: int = 2) -> bool:
        """Increment failure count for a learned rule; deletes it if threshold reached. Returns True if deleted."""
        key = host.strip().lower()
        row = await self.get_mail_rule(key)
        if not row:
            return False
        next_fails = int(row.get("fail_count") or 0) + 1
        if next_fails >= max_failures:
            await self.conn.execute("DELETE FROM mail_rules WHERE host = ?", (key,))
            await self.conn.commit()
            return True
        await self.conn.execute(
            "UPDATE mail_rules SET fail_count = ?, updated_at = ? WHERE host = ?",
            (next_fails, utc_now(), key),
        )
        await self.conn.commit()
        return False

    async def delete_mail_rule(self, host: str) -> int:
        cur = await self.conn.execute("DELETE FROM mail_rules WHERE host = ?", (host.strip().lower(),))
        await self.conn.commit()
        return cur.rowcount

    async def clear_mail_rules(self) -> int:
        cur = await self.conn.execute("DELETE FROM mail_rules")
        await self.conn.commit()
        return cur.rowcount
