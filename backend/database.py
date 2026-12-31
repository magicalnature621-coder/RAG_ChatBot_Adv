import sqlite3
from contextlib import contextmanager
import time
import hashlib
from datetime import timedelta
from threading import Lock
from dotenv import load_dotenv

load_dotenv()
_pool = None
_pool_lock = Lock()
import os
import json
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

DB_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
# Overridable so tests (or a deployment) can point at a different database file.
DB_PATH = os.environ.get("COLLEGE_RAG_DB_PATH") or os.path.join(
    DB_DIR, "college_rag.db"
)


def _now() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat()


# When a Postgres URL is configured (e.g. Neon via the Vercel integration) all
# data lives there; otherwise a local SQLite file is used. Serverless hosts
# like Vercel wipe the local disk, so a hosted database is required there.
DATABASE_URL = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL") or ""
USE_POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))


class _PgCursor:
    """Makes a psycopg cursor accept the sqlite-style "?" placeholders used below."""

    def __init__(self, cur):
        self._cur = cur

    def execute(self, sql: str, params=()):
        self._cur.execute(sql.replace("?", "%s"), params)
        return self

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount


class _PgConnection:
    def __init__(self, conn):
        self._conn = conn

    def cursor(self) -> _PgCursor:
        return _PgCursor(self._conn.cursor())

    def execute(self, sql: str, params=()) -> _PgCursor:
        return self.cursor().execute(sql, params)

    def commit(self):
        self._conn.commit()

    def close(self):
        try:
            self._conn.rollback()
        finally:
            _pool.putconn(self._conn)


def get_db_connection():
    if USE_POSTGRES:
        global _pool
        from psycopg_pool import ConnectionPool
        from psycopg.rows import dict_row

        with _pool_lock:
            if _pool is None:
                _pool = ConnectionPool(
                    DATABASE_URL,
                    open=True,
                    min_size=0,
                    max_size=6,
                    check=ConnectionPool.check_connection,
                    timeout=5,
                    kwargs={
                        "row_factory": dict_row,
                        "connect_timeout": 5,
                        "prepare_threshold": None,
                    },
                )
        return _PgConnection(_pool.getconn())
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.row_factory = sqlite3.Row
    return conn


# Auto-increment primary key syntax differs between the two databases.
_SERIAL_PK = (
    "SERIAL PRIMARY KEY" if USE_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"
)


def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()

    # 1. Users table
    cursor.execute(f"""
    CREATE TABLE IF NOT EXISTS users (
        id {_SERIAL_PK},
        username TEXT UNIQUE NOT NULL,
        email TEXT,
        password_hash TEXT NOT NULL,
        salt TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """)

    # 2. Chat sessions table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS sessions (
        id TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
    )
    """)

    # 3. Chat messages table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS messages (
        id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        sources_json TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
    )
    """)

    # 5. Auth tokens table (login sessions survive restarts and can be revoked)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS auth_tokens (
        token TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
    )
    """)

    for ddl in [
        "CREATE UNIQUE INDEX IF NOT EXISTS user_lower ON users(LOWER(username))",
        "CREATE INDEX IF NOT EXISTS by_session ON messages(session_id,created_at)",
        "CREATE INDEX IF NOT EXISTS by_owner ON sessions(user_id,updated_at)",
        "CREATE TABLE IF NOT EXISTS migrations (version INTEGER PRIMARY KEY)",
        "CREATE TABLE IF NOT EXISTS limits (bucket TEXT PRIMARY KEY, amount INTEGER NOT NULL, expires BIGINT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS events (ref TEXT PRIMARY KEY, at BIGINT, category TEXT, duration INTEGER, provider TEXT, units INTEGER)",
        "CREATE INDEX IF NOT EXISTS event_time ON events(at)",
        "CREATE TABLE IF NOT EXISTS ratings (message_id TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE, helpful INTEGER NOT NULL)",
        "CREATE TABLE IF NOT EXISTS admins (user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE)",
        "INSERT INTO migrations(version) VALUES (1) ON CONFLICT DO NOTHING",
    ]:
        cursor.execute(ddl)
    if USE_POSTGRES:
        cursor.execute("LOCK TABLE migrations IN EXCLUSIVE MODE")
    if not cursor.execute("SELECT version FROM migrations WHERE version=2").fetchone():
        cursor.execute("ALTER TABLE messages ADD COLUMN ordinal BIGINT")
        cursor.execute("""WITH numbered AS (
              SELECT id,ROW_NUMBER() OVER(PARTITION BY session_id ORDER BY created_at,
                 CASE WHEN role='user' THEN 0 ELSE 1 END,id) AS pos FROM messages)
              UPDATE messages SET ordinal=(SELECT pos FROM numbered WHERE numbered.id=messages.id)""")
        cursor.execute(
            "CREATE UNIQUE INDEX message_sequence ON messages(session_id,ordinal)"
        )
        cursor.execute("INSERT INTO migrations VALUES (2)")
    conn.commit()
    conn.close()


@contextmanager
def transaction():
    conn = get_db_connection()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def row(sql, *params):
    with transaction() as conn:
        data = conn.execute(sql, params).fetchone()
        return dict(data) if data else {}


def execute(sql, *params):
    with transaction() as conn:
        return conn.execute(sql, params).rowcount


def reconcile_tokens(window, reserved, actual):
    """Release unused estimated tokens only in the original daily bucket."""
    if not (0 < actual < reserved):
        return
    key = hashlib.sha256(f"remote-budget/{window}".encode()).hexdigest()
    execute(
        "UPDATE limits SET amount=amount-? WHERE bucket=? AND amount>=?",
        reserved - actual,
        key,
        reserved,
    )


def spend(name, seconds, limit, amount=1):
    # One conditional statement handles races across worker processes.
    if amount < 1 or amount > limit:
        return False
    window = int(time.time()) // seconds
    key = hashlib.sha256(f"{name}/{window}".encode()).hexdigest()
    return bool(
        row(
            """INSERT INTO limits(bucket,amount,expires) VALUES (?,?,?)
        ON CONFLICT(bucket) DO UPDATE SET amount=limits.amount+excluded.amount
        WHERE limits.amount+excluded.amount<=? RETURNING amount""",
            key,
            amount,
            (window + 1) * seconds,
            limit,
        )
    )


def record(ref, category, duration=0, provider="", units=0):
    execute(
        "INSERT INTO events VALUES (?,?,?,?,?,?)",
        ref,
        int(time.time()),
        category,
        duration,
        provider,
        units,
    )


def retention():
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with transaction() as conn:
        conn.execute("DELETE FROM limits WHERE expires<?", (int(time.time()),))
        conn.execute("DELETE FROM events WHERE at<?", (int(time.time()) - 30 * 86400,))
        conn.execute(
            "DELETE FROM auth_tokens WHERE created_at<?",
            ((now - timedelta(hours=12)).isoformat(),),
        )
        conn.execute(
            "DELETE FROM users WHERE substr(username,1,1)=? AND created_at<?",
            ("~", (now - timedelta(hours=12)).isoformat()),
        )
        conn.execute(
            "DELETE FROM sessions WHERE updated_at<?",
            ((now - timedelta(days=30)).isoformat(),),
        )


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


# --- User Operations ---
def get_user_by_username(username: str) -> Optional[Dict[str, Any]]:
    with transaction() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (username,)
        ).fetchone()
    return dict(row) if row else None


def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    with transaction() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def create_user(username: str, email: str, password_hash: str, salt: str) -> int:
    with transaction() as conn:
        r = conn.execute(
            "INSERT INTO users (username,email,password_hash,salt,created_at) VALUES (?,?,?,?,?) ON CONFLICT DO NOTHING RETURNING id",
            (username, email, password_hash, salt, _now()),
        ).fetchone()
        return r["id"] if r else None


# --- Auth Token Operations ---
def save_auth_token(token: str, user_id: int):
    with transaction() as conn:
        conn.execute(
            "INSERT INTO auth_tokens (token, user_id, created_at) VALUES (?, ?, ?)",
            (digest(token), user_id, _now()),
        )


def get_auth_token_user_id(token: str) -> Optional[int]:
    with transaction() as conn:
        row = conn.execute(
            "SELECT user_id FROM auth_tokens WHERE token = ? AND created_at >= ?",
            (
                digest(token),
                (
                    datetime.now(timezone.utc).replace(tzinfo=None)
                    - timedelta(hours=12)
                ).isoformat(),
            ),
        ).fetchone()
    return row["user_id"] if row else None


def delete_auth_token(token: str):
    with transaction() as conn:
        conn.execute("DELETE FROM auth_tokens WHERE token = ?", (digest(token),))


# --- Session Operations ---
def get_user_sessions(user_id: int, offset=0) -> List[Dict[str, Any]]:
    with transaction() as conn:
        rows = conn.execute(
            "SELECT * FROM sessions WHERE user_id = ? ORDER BY updated_at DESC, id DESC LIMIT 50 OFFSET ?",
            (user_id, offset),
        ).fetchall()
    return [dict(r) for r in rows]


def get_session_by_id(session_id: str) -> Optional[Dict[str, Any]]:
    with transaction() as conn:
        row = conn.execute(
            "SELECT * FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
    return dict(row) if row else None


def create_session(session_id: str, user_id: int, title: str) -> Dict[str, Any]:
    now = _now()
    with transaction() as conn:
        conn.execute(
            "INSERT INTO sessions (id, user_id, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (session_id, user_id, title, now, now),
        )
    return {
        "id": session_id,
        "user_id": user_id,
        "title": title,
        "created_at": now,
        "updated_at": now,
    }


def delete_session(session_id: str, user_id: int) -> bool:
    with transaction() as conn:
        cursor = conn.cursor()
        # Ownership check first, so one user can never wipe another user's messages.
        cursor.execute(
            "DELETE FROM sessions WHERE id = ? AND user_id = ?", (session_id, user_id)
        )
        affected = cursor.rowcount > 0
        if affected:
            cursor.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
    return affected


# --- Message Operations ---
def get_session_messages(session_id: str, limit=50, offset=0) -> List[Dict[str, Any]]:
    with transaction() as conn:
        rows = conn.execute(
            "SELECT * FROM messages WHERE session_id = ? ORDER BY ordinal DESC LIMIT ? OFFSET ?",
            (session_id, limit, offset),
        ).fetchall()
    result = []
    for r in reversed(rows):
        d = dict(r)
        if d.get("sources_json"):
            try:
                d["sources"] = json.loads(d["sources_json"])
            except Exception:
                d["sources"] = []
        else:
            d["sources"] = []
        result.append(d)
    return result
