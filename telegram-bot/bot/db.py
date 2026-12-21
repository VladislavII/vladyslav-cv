"""SQLite через aiosqlite: обработанные посты и инциденты модерации."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiosqlite

# Статусы инцидента
STATUS_PENDING = "pending"        # ждёт решения админа
STATUS_PROCESSING = "processing"  # админ нажал кнопку, действие выполняется
STATUS_BANNED = "banned"
STATUS_DELETED = "deleted"
STATUS_IGNORED = "ignored"
FINAL_STATUSES = (STATUS_BANNED, STATUS_DELETED, STATUS_IGNORED)

_TS_FORMAT = "%Y-%m-%d %H:%M:%S"

SCHEMA = """
CREATE TABLE IF NOT EXISTS processed_posts (
    post_key         TEXT PRIMARY KEY,
    chat_id          INTEGER NOT NULL,
    message_id       INTEGER NOT NULL,
    reply_message_id INTEGER,
    created_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS incidents (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at       TEXT NOT NULL,
    chat_id          INTEGER NOT NULL,
    message_id       INTEGER NOT NULL,
    user_id          INTEGER,
    username         TEXT,
    full_name        TEXT,
    detector         TEXT NOT NULL,
    rule_name        TEXT NOT NULL,
    severity         TEXT NOT NULL,
    matched_fragment TEXT,
    matched_in       TEXT,
    message_text     TEXT,
    message_link     TEXT,
    is_edited        INTEGER NOT NULL DEFAULT 0,
    auto_deleted     INTEGER NOT NULL DEFAULT 0,
    card_chat_id     INTEGER,
    card_message_id  INTEGER,
    status           TEXT NOT NULL DEFAULT 'pending',
    resolved_by_id   INTEGER,
    resolved_by_name TEXT,
    resolved_at      TEXT,
    resolution_note  TEXT
);

CREATE INDEX IF NOT EXISTS idx_incidents_created ON incidents(created_at);
CREATE INDEX IF NOT EXISTS idx_incidents_message ON incidents(chat_id, message_id);
"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(_TS_FORMAT)


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.strptime(value, _TS_FORMAT).replace(tzinfo=timezone.utc)


@dataclass
class Incident:
    id: int
    created_at: datetime
    chat_id: int
    message_id: int
    user_id: int | None
    username: str | None
    full_name: str | None
    detector: str
    rule_name: str
    severity: str
    matched_fragment: str | None
    matched_in: str | None
    message_text: str | None
    message_link: str | None
    is_edited: bool
    auto_deleted: bool
    card_chat_id: int | None
    card_message_id: int | None
    status: str
    resolved_by_id: int | None
    resolved_by_name: str | None
    resolved_at: datetime | None
    resolution_note: str | None

    @classmethod
    def from_row(cls, row: aiosqlite.Row) -> "Incident":
        return cls(
            id=row["id"],
            created_at=parse_ts(row["created_at"]),  # type: ignore[arg-type]
            chat_id=row["chat_id"],
            message_id=row["message_id"],
            user_id=row["user_id"],
            username=row["username"],
            full_name=row["full_name"],
            detector=row["detector"],
            rule_name=row["rule_name"],
            severity=row["severity"],
            matched_fragment=row["matched_fragment"],
            matched_in=row["matched_in"],
            message_text=row["message_text"],
            message_link=row["message_link"],
            is_edited=bool(row["is_edited"]),
            auto_deleted=bool(row["auto_deleted"]),
            card_chat_id=row["card_chat_id"],
            card_message_id=row["card_message_id"],
            status=row["status"],
            resolved_by_id=row["resolved_by_id"],
            resolved_by_name=row["resolved_by_name"],
            resolved_at=parse_ts(row["resolved_at"]),
            resolution_note=row["resolution_note"],
        )


@dataclass
class PeriodStats:
    total: int = 0
    auto_deleted: int = 0
    banned: int = 0
    deleted: int = 0
    ignored: int = 0
    pending: int = 0


class Database:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._conn: aiosqlite.Connection | None = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not connected")
        return self._conn

    async def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.executescript(SCHEMA)
        # Если бот упал посреди обработки кнопки — вернуть карточки в очередь.
        await self._conn.execute(
            "UPDATE incidents SET status = ? WHERE status = ?", (STATUS_PENDING, STATUS_PROCESSING)
        )
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    # ---------- processed_posts ----------

    async def claim_post(self, post_key: str, chat_id: int, message_id: int) -> bool:
        """Атомарно «занимает» пост. True — пост новый и его нужно обработать."""
        cur = await self.conn.execute(
            "INSERT OR IGNORE INTO processed_posts (post_key, chat_id, message_id, created_at) VALUES (?, ?, ?, ?)",
            (post_key, chat_id, message_id, _ts(utcnow())),
        )
        await self.conn.commit()
        return cur.rowcount == 1

    async def set_post_reply(self, post_key: str, reply_message_id: int) -> None:
        await self.conn.execute(
            "UPDATE processed_posts SET reply_message_id = ? WHERE post_key = ?", (reply_message_id, post_key)
        )
        await self.conn.commit()

    async def release_post(self, post_key: str) -> None:
        """Снять отметку (если ответить под постом не удалось)."""
        await self.conn.execute("DELETE FROM processed_posts WHERE post_key = ?", (post_key,))
        await self.conn.commit()

    # ---------- incidents ----------

    async def incident_exists(self, chat_id: int, message_id: int, rule_name: str) -> bool:
        cur = await self.conn.execute(
            "SELECT 1 FROM incidents WHERE chat_id = ? AND message_id = ? AND rule_name = ? LIMIT 1",
            (chat_id, message_id, rule_name),
        )
        return await cur.fetchone() is not None

    async def create_incident(
        self,
        *,
        chat_id: int,
        message_id: int,
        user_id: int | None,
        username: str | None,
        full_name: str | None,
        detector: str,
        rule_name: str,
        severity: str,
        matched_fragment: str | None,
        matched_in: str | None,
        message_text: str | None,
        message_link: str | None,
        is_edited: bool,
        auto_deleted: bool,
    ) -> int:
        cur = await self.conn.execute(
            """
            INSERT INTO incidents (
                created_at, chat_id, message_id, user_id, username, full_name, detector, rule_name,
                severity, matched_fragment, matched_in, message_text, message_link, is_edited, auto_deleted, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _ts(utcnow()), chat_id, message_id, user_id, username, full_name, detector, rule_name,
                severity, matched_fragment, matched_in, message_text, message_link,
                int(is_edited), int(auto_deleted), STATUS_PENDING,
            ),
        )
        await self.conn.commit()
        return int(cur.lastrowid)  # type: ignore[arg-type]

    async def set_card(self, incident_id: int, card_chat_id: int, card_message_id: int) -> None:
        await self.conn.execute(
            "UPDATE incidents SET card_chat_id = ?, card_message_id = ? WHERE id = ?",
            (card_chat_id, card_message_id, incident_id),
        )
        await self.conn.commit()

    async def get_incident(self, incident_id: int) -> Incident | None:
        cur = await self.conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,))
        row = await cur.fetchone()
        return Incident.from_row(row) if row else None

    async def claim_incident(self, incident_id: int) -> bool:
        """pending → processing. False, если карточку уже обработал кто-то другой."""
        cur = await self.conn.execute(
            "UPDATE incidents SET status = ? WHERE id = ? AND status = ?",
            (STATUS_PROCESSING, incident_id, STATUS_PENDING),
        )
        await self.conn.commit()
        return cur.rowcount == 1

    async def release_incident(self, incident_id: int) -> None:
        """processing → pending (действие не удалось, карточка снова активна)."""
        await self.conn.execute(
            "UPDATE incidents SET status = ? WHERE id = ? AND status = ?",
            (STATUS_PENDING, incident_id, STATUS_PROCESSING),
        )
        await self.conn.commit()

    async def resolve_incident(
        self, incident_id: int, *, status: str, admin_id: int, admin_name: str, note: str | None = None
    ) -> None:
        if status not in FINAL_STATUSES:
            raise ValueError(f"Unknown final status: {status}")
        await self.conn.execute(
            """
            UPDATE incidents
               SET status = ?, resolved_by_id = ?, resolved_by_name = ?, resolved_at = ?, resolution_note = ?
             WHERE id = ?
            """,
            (status, admin_id, admin_name, _ts(utcnow()), note, incident_id),
        )
        await self.conn.commit()

    async def stats_since(self, since: datetime) -> PeriodStats:
        cur = await self.conn.execute(
            """
            SELECT COUNT(*)                                        AS total,
                   COALESCE(SUM(auto_deleted), 0)                  AS auto_deleted,
                   COALESCE(SUM(status = 'banned'), 0)             AS banned,
                   COALESCE(SUM(status = 'deleted'), 0)            AS deleted,
                   COALESCE(SUM(status = 'ignored'), 0)            AS ignored,
                   COALESCE(SUM(status IN ('pending', 'processing')), 0) AS pending
              FROM incidents
             WHERE created_at >= ?
            """,
            (_ts(since),),
        )
        row = await cur.fetchone()
        return PeriodStats(
            total=row["total"],
            auto_deleted=row["auto_deleted"],
            banned=row["banned"],
            deleted=row["deleted"],
            ignored=row["ignored"],
            pending=row["pending"],
        )

    async def stats(self) -> tuple[PeriodStats, PeriodStats]:
        now = utcnow()
        return await self.stats_since(now - timedelta(days=1)), await self.stats_since(now - timedelta(days=7))
