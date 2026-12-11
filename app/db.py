"""Database setup supporting both local SQLite and Supabase/PostgreSQL via DATABASE_URL."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

DB_PATH = Path(os.getenv("DATABASE_PATH", str(Path(__file__).resolve().parent.parent / "gift_split.db")))
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()


def is_postgres() -> bool:
    return DATABASE_URL.startswith(("postgres://", "postgresql://"))


class DBConnection:
    """Thin wrapper unifying sqlite3 and psycopg3 cursor/query semantics."""

    def __init__(self, raw_conn: Any, postgres: bool) -> None:
        self._conn = raw_conn
        self._postgres = postgres

    def _prepare(self, sql: str) -> str:
        return sql.replace("?", "%s") if self._postgres else sql

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> Any:
        return self._conn.execute(self._prepare(sql), params)

    def executemany(self, sql: str, seq_of_params: list[tuple[Any, ...]]) -> None:
        prepared = self._prepare(sql)
        if self._postgres:
            with self._conn.cursor() as cur:
                cur.executemany(prepared, seq_of_params)
        else:
            self._conn.executemany(prepared, seq_of_params)

    def commit(self) -> None:
        self._conn.commit()


@contextmanager
def get_connection() -> Iterator[DBConnection]:
    if is_postgres():
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
            yield DBConnection(conn, postgres=True)
    else:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield DBConnection(conn, postgres=False)
        finally:
            conn.close()


def init_db() -> None:
    """Create tables if missing and seed initial sample data if empty."""
    pg = is_postgres()
    id_col = "SERIAL PRIMARY KEY" if pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    now_default = "CURRENT_TIMESTAMP" if pg else "(datetime('now', 'localtime'))"

    ddl_statements = [
        f"""
        CREATE TABLE IF NOT EXISTS friends (
            id {id_col},
            name TEXT NOT NULL,
            birth_month INTEGER NOT NULL CHECK (birth_month BETWEEN 1 AND 12),
            birth_day INTEGER NOT NULL CHECK (birth_day BETWEEN 1 AND 31),
            contact TEXT DEFAULT '',
            memo TEXT DEFAULT '',
            created_at TEXT DEFAULT {now_default}
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS pools (
            id {id_col},
            slug TEXT NOT NULL UNIQUE,
            recipient_name TEXT NOT NULL,
            recipient_friend_id INTEGER REFERENCES friends(id) ON DELETE SET NULL,
            gift_title TEXT NOT NULL,
            target_amount INTEGER NOT NULL CHECK (target_amount > 0),
            target_participants INTEGER NOT NULL DEFAULT 0,
            round_unit INTEGER NOT NULL DEFAULT 100,
            deadline TEXT NOT NULL,
            organizer_name TEXT NOT NULL,
            toss_link TEXT DEFAULT '',
            kakaopay_link TEXT DEFAULT '',
            bank_account TEXT DEFAULT '',
            webhook_url TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed', 'completed')),
            created_at TEXT DEFAULT {now_default}
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS participants (
            id {id_col},
            pool_id INTEGER NOT NULL REFERENCES pools(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            friend_id INTEGER REFERENCES friends(id) ON DELETE SET NULL,
            payment_status TEXT NOT NULL DEFAULT 'pending'
                CHECK (payment_status IN ('pending', 'self_reported', 'confirmed')),
            paid_amount INTEGER NOT NULL DEFAULT 0,
            note TEXT DEFAULT '',
            joined_at TEXT DEFAULT {now_default},
            UNIQUE(pool_id, name)
        )
        """,
    ]

    with get_connection() as conn:
        for stmt in ddl_statements:
            conn.execute(stmt)

        # Safe migration for existing databases (SQLite & PostgreSQL)
        if pg:
            conn.execute("ALTER TABLE pools ADD COLUMN IF NOT EXISTS target_participants INTEGER NOT NULL DEFAULT 0")
        else:
            cols = [r["name"] for r in conn.execute("PRAGMA table_info(pools)").fetchall()]
            if "target_participants" not in cols:
                conn.execute("ALTER TABLE pools ADD COLUMN target_participants INTEGER NOT NULL DEFAULT 0")

        row = conn.execute("SELECT COUNT(*) AS cnt FROM friends").fetchone()
        friend_count = row["cnt"] if isinstance(row, dict) else row[0]

        if friend_count == 0:
            conn.executemany(
                "INSERT INTO friends (name, birth_month, birth_day, contact, memo) VALUES (?, ?, ?, ?, ?)",
                [
                    ("김민수", 12, 22, "카톡: minsu", "에어팟/테크 기기 좋아함"),
                    ("이서연", 1, 8, "카톡: seoyeon", "향수/디퓨저 선호"),
                    ("박지훈", 3, 15, "카톡: jihoon", "위스키/와인 좋아함"),
                    ("최유진", 5, 4, "카톡: yujin", "캠핑/커피 용품"),
                    ("정현우", 8, 19, "카톡: hyunwoo", "운동화/러닝"),
                ],
            )
            pool_row = conn.execute(
                """
                INSERT INTO pools (
                    slug, recipient_name, recipient_friend_id, gift_title,
                    target_amount, target_participants, round_unit, deadline, organizer_name,
                    toss_link, kakaopay_link, bank_account, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                RETURNING id
                """,
                (
                    "minsu-bday-2026",
                    "김민수",
                    1,
                    "에어팟 프로 3",
                    329000,
                    5,
                    100,
                    "2026-12-20",
                    "총무(나)",
                    "https://toss.me/example",
                    "https://qr.kakaopay.com/example",
                    "카카오뱅크 3333-01-1234567 (홍길동)",
                    "open",
                ),
            ).fetchone()
            pool_id = pool_row["id"] if isinstance(pool_row, dict) else pool_row[0]
            conn.executemany(
                "INSERT INTO participants (pool_id, name, friend_id, payment_status, paid_amount) VALUES (?, ?, ?, ?, ?)",
                [
                    (pool_id, "총무(나)", None, "confirmed", 82300),
                    (pool_id, "이서연", 2, "confirmed", 82300),
                    (pool_id, "박지훈", 3, "self_reported", 82300),
                    (pool_id, "최유진", 4, "pending", 0),
                ],
            )
        conn.commit()


def rows_to_dicts(rows: list[Any]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]
