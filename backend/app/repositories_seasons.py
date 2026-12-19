import sqlite3
import uuid
from typing import Any
from fastapi import HTTPException
from backend.app.core.database import get_connection
from backend.app.core.errors import conflict
from backend.app.core.errors import not_found
from backend.app.core.time import now_iso
from backend.app.repositories_users import _fetchone


def _check_plot_reference(conn: sqlite3.Connection, user_id: str, plot_id: str | None) -> None:
    """调用方持有写锁，防止校验后地块被移入回收站。"""
    if not plot_id:
        return
    plot = conn.execute(
        "SELECT 1 FROM plots WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
        (plot_id, user_id),
    ).fetchone()
    if plot is None:
        raise conflict("关联地块已变化，请刷新后重新选择。")


SEASON_VISIBLE = (
    "EXISTS (SELECT 1 FROM plots p "
    "WHERE p.id=plot_seasons.plot_id "
    "AND p.user_id=plot_seasons.user_id AND p.deleted_at IS NULL)"
)


def public_season(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "is_demo": bool(record.get("is_demo", False)),
        "id": record["id"],
        "plot_id": record["plot_id"],
        "crop": record["crop"],
        "started_on": record["started_on"],
        "ended_on": record["ended_on"],
        "active": record["ended_on"] is None,
        "notes": record["notes"],
        "created_at": record["created_at"],
        "updated_at": record["updated_at"],
    }


def _insert_season(
    conn: sqlite3.Connection, user_id: str, plot_id: str, crop: str,
    started_on: str | None, notes: str,
) -> dict[str, Any]:
    season_id = uuid.uuid4().hex
    timestamp = now_iso()
    _check_plot_reference(conn, user_id, plot_id)
    try:
        conn.execute(
            """INSERT INTO plot_seasons
                (id, user_id, plot_id, crop, started_on, ended_on, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?)""",
            (season_id, user_id, plot_id, crop, started_on, notes, timestamp, timestamp),
        )
    except sqlite3.IntegrityError as exc:
        if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE and "plot_seasons.plot_id" in str(exc):
            raise conflict("该地块已有进行中的茬次，请刷新后重试。") from exc
        raise
    return public_season(dict(conn.execute("SELECT * FROM plot_seasons WHERE id=?", (season_id,)).fetchone()))


def create_season(
    user_id: str, plot_id: str, crop: str, started_on: str | None, notes: str,
) -> dict[str, Any]:
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return _insert_season(conn, user_id, plot_id, crop, started_on, notes)


def get_season(season_id: str) -> dict[str, Any] | None:
    return _fetchone("SELECT * FROM plot_seasons WHERE id = ? AND " + SEASON_VISIBLE, (season_id,))


def get_active_season(plot_id: str) -> dict[str, Any] | None:
    """地块进行中的那一茬；部分唯一索引保证最多只有一条。"""
    return _fetchone(
        "SELECT * FROM plot_seasons WHERE plot_id = ? AND ended_on IS NULL AND " + SEASON_VISIBLE,
        (plot_id,),
    )


def list_seasons(user_id: str, *, plot_id: str | None = None) -> list[dict[str, Any]]:
    conditions = ["user_id = ?", SEASON_VISIBLE]
    params: list[Any] = [user_id]
    if plot_id:
        conditions.append("plot_id = ?")
        params.append(plot_id)
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM plot_seasons WHERE " + " AND ".join(conditions)
            + " ORDER BY started_on DESC, id DESC",
            tuple(params),
        ).fetchall()
    return [public_season(dict(row)) for row in rows]


def _validate_season_record_dates(
    conn: sqlite3.Connection, season_id: str, started_on: str | None, ended_on: str | None,
) -> None:
    if started_on and ended_on and ended_on < started_on:
        raise HTTPException(status_code=422, detail="结束日期不能早于开始日期。")
    # 不过滤 deleted_at：回收站台账仍保留归茬关系，必须一并保护。
    impact = conn.execute(
        """SELECT COUNT(*) AS total, COALESCE(SUM(deleted_at IS NOT NULL), 0) AS trashed
        FROM farm_records WHERE season_id=? AND
            ((? IS NOT NULL AND happened_on<?) OR (? IS NOT NULL AND happened_on>?))""",
        (season_id, started_on, started_on, ended_on, ended_on),
    ).fetchone()
    if impact["total"]:
        raise conflict(f"修改日期会使 {impact['total']} 条台账超出该茬次范围（含回收站 {impact['trashed']} 条）。"
                       "请核对台账，保留能够覆盖这些作业日期的茬次起止日期后重试；未修改任何记录。")


def _update_season_row(
    conn: sqlite3.Connection, season_id: str, crop: str, started_on: str | None,
    ended_on: str | None, notes: str,
) -> dict[str, Any]:
    current = conn.execute("SELECT * FROM plot_seasons WHERE id=?", (season_id,)).fetchone()
    if not current:
        raise not_found("茬次不存在。")
    _check_plot_reference(conn, current["user_id"], current["plot_id"])
    _validate_season_record_dates(conn, season_id, started_on, ended_on)
    try:
        conn.execute(
            """UPDATE plot_seasons SET crop=?, started_on=?, ended_on=?, notes=?, updated_at=? WHERE id=?""",
            (crop, started_on, ended_on, notes, now_iso(), season_id),
        )
    except sqlite3.IntegrityError as exc:
        if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE and "plot_seasons.plot_id" in str(exc):
            raise conflict("该地块已有进行中的茬次，请刷新后重试。") from exc
        raise
    return public_season(dict(conn.execute("SELECT * FROM plot_seasons WHERE id=?", (season_id,)).fetchone()))


def update_season(
    season_id: str, crop: str, started_on: str | None, ended_on: str | None, notes: str,
) -> dict[str, Any]:
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return _update_season_row(conn, season_id, crop, started_on, ended_on, notes)


def delete_season(season_id: str) -> None:
    """删掉一茬。它的作业记录变回「未归茬」，不连带删除。"""
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("SELECT * FROM plot_seasons WHERE id=?", (season_id,)).fetchone()
        if not current:
            raise not_found("茬次不存在。")
        _check_plot_reference(conn, current["user_id"], current["plot_id"])
        if conn.execute(
            "SELECT 1 FROM farm_records WHERE season_id=? AND deleted_at IS NOT NULL LIMIT 1",
            (season_id,),
        ).fetchone():
            raise conflict("该茬次关联回收站台账，请先恢复或最终删除这些台账。")
        conn.execute("UPDATE farm_records SET season_id = NULL WHERE season_id = ?", (season_id,))
        conn.execute("DELETE FROM plot_seasons WHERE id = ?", (season_id,))
