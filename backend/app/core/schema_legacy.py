import sqlite3
import uuid

from backend.app.core.time import now_iso


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def upgrade(conn: sqlite3.Connection, tables: set[str], baseline: tuple[str, ...]) -> None:
    for table in ("chat_messages", "chat_sessions", "idempotency_requests", "user_model_credentials"):
        conn.execute(f"DROP TABLE IF EXISTS {table}")
    if "preferred_model" in _columns(conn, "users"):
        conn.execute("ALTER TABLE users DROP COLUMN preferred_model")
    if "auth_tokens" in tables and "token_hash" not in _columns(conn, "auth_tokens"):
        conn.execute("DROP TABLE auth_tokens")
    old_tools = conn.execute("SELECT sql FROM sqlite_master WHERE name='tool_records' AND type='table'").fetchone()
    rebuild_tools = old_tools and "CHECK" in old_tools[0].upper()
    if rebuild_tools:
        conn.execute("ALTER TABLE tool_records RENAME TO legacy_tool_records")
    for statement in baseline:
        conn.execute(statement)
    if rebuild_tools:
        columns = "id, user_id, kind, crop, payload, result, mode, created_at"
        conn.execute(f"INSERT INTO tool_records ({columns}) SELECT {columns} FROM legacy_tool_records")
        conn.execute("DROP TABLE legacy_tool_records")
    flag = "INTEGER NOT NULL DEFAULT 0"
    for table, additions in {
        "users": (("is_guest", flag), ("onboarding_skipped", flag), ("recovery_code_hash", "TEXT")),
        "plots": (("is_demo", flag), ("deleted_at", "TEXT")),
        "farm_records": (("material", "TEXT"), ("safe_days", "INTEGER"), ("yield_kg", "REAL"),
                         ("unit_price", "REAL"), ("season_id", "TEXT"), ("is_demo", flag), ("deleted_at", "TEXT")),
        "plot_seasons": (("is_demo", flag),),
        "farm_tasks": (("is_demo", flag),),
    }.items():
        existing = _columns(conn, table)
        for column, definition in additions:
            if column not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    plot_columns = _columns(conn, "plots")
    if "crop" in plot_columns:
        timestamp = now_iso()
        rows = conn.execute("SELECT id, user_id, crop, planted_on FROM plots").fetchall()
        for row in rows:
            plot_id, user_id, crop, planted_on = row[0], row[1], row[2], row[3]
            if not (crop or "").strip():
                continue
            season_id = uuid.uuid4().hex
            conn.execute(
                """
                INSERT INTO plot_seasons
                    (id, user_id, plot_id, crop, started_on, ended_on, notes, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, NULL, '', ?, ?)
                """,
                (season_id, user_id, plot_id, crop.strip(), planted_on, timestamp, timestamp),
            )
            conn.execute("UPDATE farm_records SET season_id = ? WHERE plot_id = ?", (season_id, plot_id))
        conn.execute("ALTER TABLE plots DROP COLUMN crop")
        conn.execute("ALTER TABLE plots DROP COLUMN planted_on")
