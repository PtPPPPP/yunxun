import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from fastapi import HTTPException

from backend.app.core.config import get_settings
from backend.app.core import schema_legacy


logger = logging.getLogger("yunxun.backend.database")
SCHEMA_VERSION = 100


def get_db_path() -> Path:
    return Path(get_settings().db_path)


def ensure_parent_dir() -> None:
    get_db_path().parent.mkdir(parents=True, exist_ok=True)


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    ensure_parent_dir()
    # 每个同步业务单元独占连接；保留 SQLite 默认的同线程校验。
    connection = sqlite3.connect(get_db_path(), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


TABLES = (
    """CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        username TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        display_name TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        is_guest INTEGER NOT NULL DEFAULT 0,
        onboarding_skipped INTEGER NOT NULL DEFAULT 0,
        recovery_code_hash TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS auth_tokens (
        token_hash TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY(user_id) REFERENCES users(id)
    )""",
    """CREATE TABLE IF NOT EXISTS tool_records (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        crop TEXT NOT NULL,
        payload TEXT,
        result TEXT NOT NULL,
        mode TEXT NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
    )""",
    """CREATE TABLE IF NOT EXISTS plots (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        name TEXT NOT NULL,
        area_mu REAL NOT NULL,
        soil_type TEXT NOT NULL,
        irrigation TEXT NOT NULL,
        notes TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        is_demo INTEGER NOT NULL DEFAULT 0,
        deleted_at TEXT,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
    )""",
    """CREATE TABLE IF NOT EXISTS farm_records (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        plot_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        happened_on TEXT NOT NULL,
        crop TEXT NOT NULL DEFAULT '',
        detail TEXT NOT NULL DEFAULT '',
        quantity TEXT NOT NULL DEFAULT '',
        cost REAL,
        created_at TEXT NOT NULL,
        material TEXT,
        safe_days INTEGER,
        yield_kg REAL,
        unit_price REAL,
        season_id TEXT,
        is_demo INTEGER NOT NULL DEFAULT 0,
        deleted_at TEXT,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(plot_id) REFERENCES plots(id) ON DELETE CASCADE
    )""",
    """CREATE TABLE IF NOT EXISTS farm_tasks (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        plot_id TEXT,
        title TEXT NOT NULL,
        due_on TEXT NOT NULL,
        done_at TEXT,
        notes TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        is_demo INTEGER NOT NULL DEFAULT 0,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(plot_id) REFERENCES plots(id) ON DELETE CASCADE
    )""",
    """CREATE TABLE IF NOT EXISTS plot_seasons (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        plot_id TEXT NOT NULL,
        crop TEXT NOT NULL,
        started_on TEXT,
        ended_on TEXT,
        notes TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        is_demo INTEGER NOT NULL DEFAULT 0,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(plot_id) REFERENCES plots(id) ON DELETE CASCADE
    )""",
    """CREATE TABLE IF NOT EXISTS demo_data_state (
        user_id TEXT PRIMARY KEY,
        loaded INTEGER NOT NULL DEFAULT 0,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
    )""",
)

INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_auth_tokens_expires_at ON auth_tokens(expires_at)",
    "CREATE INDEX IF NOT EXISTS idx_tool_records_user_kind_created ON tool_records(user_id, kind, created_at DESC, id DESC)",
    "CREATE INDEX IF NOT EXISTS idx_plots_user_updated ON plots(user_id, updated_at DESC, id DESC)",
    "CREATE INDEX IF NOT EXISTS idx_farm_records_user_plot_date ON farm_records(user_id, plot_id, happened_on DESC, id DESC)",
    "CREATE INDEX IF NOT EXISTS idx_farm_tasks_user_due ON farm_tasks(user_id, done_at, due_on, id)",
    "CREATE INDEX IF NOT EXISTS idx_plot_seasons_user_plot_started ON plot_seasons(user_id, plot_id, started_on DESC, id DESC)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_plot_seasons_one_active ON plot_seasons(plot_id) WHERE ended_on IS NULL",
    "CREATE INDEX IF NOT EXISTS idx_farm_records_season_created ON farm_records(season_id, happened_on DESC, id DESC)",
    "CREATE INDEX IF NOT EXISTS idx_plots_user_deleted ON plots(user_id, deleted_at)",
    "CREATE INDEX IF NOT EXISTS idx_farm_records_user_deleted ON farm_records(user_id, deleted_at)",
)


def migrate_schema(conn: sqlite3.Connection) -> tuple[int, list[str]]:
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version not in range(13) and version != SCHEMA_VERSION:
            raise sqlite3.DatabaseError(
                f"数据库 Schema 版本 {version} 高于当前代码支持的 {SCHEMA_VERSION}。"
            )
        tables = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT GLOB 'sqlite_*'"
        )}
        if (version == SCHEMA_VERSION and "farm_tasks" in tables
                and conn.execute("SELECT 1 FROM pragma_table_info('plot_seasons') WHERE name='is_demo'").fetchone()
                and conn.execute("SELECT 1 FROM pragma_table_info('farm_records') WHERE name='deleted_at'").fetchone()):
            return version, []
        if tables:
            schema_legacy.upgrade(conn, tables, TABLES)
        else:
            for statement in TABLES:
                conn.execute(statement)
        for statement in INDEXES:
            conn.execute(statement)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    return version, ["v2_legacy_cleanup" if tables else "v1_baseline"]


def init_db() -> None:
    db_path = get_db_path()
    try:
        with get_connection() as conn:
            current, applied = migrate_schema(conn)
            conn.execute("PRAGMA journal_mode = WAL")
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"数据库路径不可写：{db_path}") from exc
    except sqlite3.Error as exc:
        raise HTTPException(status_code=500, detail="数据库初始化失败，请检查 SQLite 文件权限。") from exc
    logger.info(
        "SQLite database initialized: %s schema_before=%s schema_target=%s migrations=%s",
        db_path, current, SCHEMA_VERSION, ",".join(applied) or "none",
    )
