import sqlite3
import uuid
from typing import Any
from fastapi import HTTPException
from backend.app.core.database import get_connection
from backend.app.core.errors import AppError
from backend.app.core.errors import ErrorCode
from backend.app.core.errors import conflict
from backend.app.core.errors import not_found
from backend.app.core.time import now_iso


def public_user(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "is_guest": bool(record.get("is_guest", False)),
        "id": record["id"],
        "username": record["username"],
        "display_name": record["display_name"],
        "created_at": record["created_at"],
    }


def _fetchone(query: str, params: tuple[Any, ...]) -> dict[str, Any] | None:
    with get_connection() as conn:
        row = conn.execute(query, params).fetchone()
    return dict(row) if row else None


def get_user_by_id(user_id: str) -> dict[str, Any] | None:
    return _fetchone("SELECT * FROM users WHERE id = ?", (user_id,))


def get_user_by_username(username: str) -> dict[str, Any] | None:
    return _fetchone("SELECT * FROM users WHERE username = ?", (username,))


def create_user(username: str, password_hash: str, display_name: str, *, is_guest: bool = False) -> dict[str, Any]:
    user_id = uuid.uuid4().hex
    timestamp = now_iso()
    with get_connection() as conn:
        try:
            conn.execute(
                """
                INSERT INTO users (id, username, password_hash, display_name, created_at, updated_at, is_guest)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (user_id, username, password_hash, display_name, timestamp, timestamp, int(is_guest)),
            )
        except sqlite3.IntegrityError as exc:
            # 并发注册可能同时通过用户名预检，最终以数据库唯一约束为准。
            if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE and "users.username" in str(exc):
                raise conflict("用户名已存在，请换一个用户名。") from exc
            raise
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row)


def update_user_profile(user_id: str, display_name: str) -> dict[str, Any]:
    updated_at = now_iso()
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE users
            SET display_name = ?, updated_at = ?
            WHERE id = ?
            """,
            (display_name, updated_at, user_id),
        )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row)


def upgrade_guest_account(
    user_id: str, username: str, password_hash: str, display_name: str,
    token_hash: str, expires_at: str,
) -> dict[str, Any]:
    """原地升级及会话替换必须一起提交；不复制或修改业务实体。"""
    timestamp = now_iso()
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("SELECT is_guest FROM users WHERE id=?", (user_id,)).fetchone()
        if not current:
            raise not_found("账号不存在。")
        if not current["is_guest"]:
            raise AppError(
                code=ErrorCode.GUEST_ALREADY_UPGRADED,
                message="账号已经保存，不能重复升级。请使用正式账号登录。",
                status_code=409,
            )
        try:
            conn.execute("""UPDATE users SET username=?, password_hash=?, display_name=?, is_guest=0, updated_at=?
                WHERE id=? AND is_guest=1""", (username, password_hash, display_name, timestamp, user_id))
        except sqlite3.IntegrityError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE and "users.username" in str(exc):
                raise conflict("用户名已存在，请换一个用户名。") from exc
            raise
        conn.execute("DELETE FROM auth_tokens WHERE user_id=?", (user_id,))
        conn.execute("INSERT INTO auth_tokens (token_hash,user_id,expires_at,created_at) VALUES (?,?,?,?)",
                     (token_hash, user_id, expires_at, timestamp))
        row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return dict(row)


def create_auth_token(
    user_id: str, token_hash: str, expires_at: str, *,
    expected_password_hash: str | None = None,
) -> None:
    with get_connection() as conn:
        if expected_password_hash is not None:
            # 登录校验与插入之间可能发生改密；写锁下复核，防止撤销后补发旧凭据会话。
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT password_hash FROM users WHERE id=?", (user_id,)).fetchone()
            if not row or row["password_hash"] != expected_password_hash:
                raise HTTPException(401, "登录状态已变化，请使用最新密码重新登录。")
        conn.execute(
            """
            INSERT INTO auth_tokens (token_hash, user_id, expires_at, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (token_hash, user_id, expires_at, now_iso()),
        )


def delete_auth_token(token_hash: str) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM auth_tokens WHERE token_hash = ?", (token_hash,))


def cleanup_expired_tokens() -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM auth_tokens WHERE expires_at < ?", (now_iso(),))


def get_user_by_token_hash(token_hash: str) -> dict[str, Any] | None:
    with get_connection() as conn:
        token_row = conn.execute(
            "SELECT * FROM auth_tokens WHERE token_hash = ? AND expires_at >= ?",
            (token_hash, now_iso()),
        ).fetchone()
        if not token_row:
            return None
        user_row = conn.execute("SELECT * FROM users WHERE id = ?", (token_row["user_id"],)).fetchone()
    return dict(user_row) if user_row else None
