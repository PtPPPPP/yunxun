import sqlite3
import uuid
from datetime import datetime
from typing import Any
from backend.app.core.database import get_connection
from backend.app.core.errors import not_found
from backend.app.core.time import now_iso
from backend.app.repositories_users import _fetchone
from backend.app.repositories_seasons import (
    _check_plot_reference,
    _insert_season,
    _update_season_row,
)
from backend.app.repositories_economics import list_harvest_safety


def public_plot(record: dict[str, Any]) -> dict[str, Any]:
    """地块投影。

    crop / planted_on 不再是地块自己的列，而是从茬次推导：优先进行中的那一茬，
    没有则退回最近一茬（「上次种的是玉米」对农户仍然有用）。这样台账的作物默认值、
    今日农活的地块带入都不用改。
    """
    season_id = record.get("season_id")
    season_ended_on = record.get("season_ended_on")
    is_active = season_id is not None and season_ended_on is None
    return {
        "is_demo": bool(record.get("is_demo", False)),
        "id": record["id"],
        "name": record["name"],
        "area_mu": float(record["area_mu"]),
        "soil_type": record["soil_type"],
        "irrigation": record["irrigation"],
        "crop": record.get("season_crop") or "",
        "planted_on": record.get("season_started_on"),
        "notes": record["notes"],
        "record_count": int(record.get("record_count") or 0),
        "open_task_count": int(record.get("open_task_count") or 0),
        "active_season": (
            {
                "id": season_id,
                "crop": record.get("season_crop") or "",
                "started_on": record.get("season_started_on"),
            }
            if is_active
            else None
        ),
        "season_record_count": int(record.get("season_record_count") or 0) if is_active else 0,
        "created_at": record["created_at"],
        "updated_at": record["updated_at"],
    }


def _insert_plot(
    conn: sqlite3.Connection, user_id: str, name: str, area_mu: float,
    soil_type: str, irrigation: str, notes: str,
) -> dict[str, Any]:
    plot_id = uuid.uuid4().hex
    timestamp = now_iso()
    conn.execute(
        """INSERT INTO plots (id, user_id, name, area_mu, soil_type, irrigation, notes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (plot_id, user_id, name, area_mu, soil_type, irrigation, notes, timestamp, timestamp),
    )
    return public_plot(dict(conn.execute("SELECT * FROM plots WHERE id=?", (plot_id,)).fetchone()))


def create_plot(
    user_id: str, name: str, area_mu: float, soil_type: str, irrigation: str, notes: str,
) -> dict[str, Any]:
    with get_connection() as conn:
        return _insert_plot(conn, user_id, name, area_mu, soil_type, irrigation, notes)


def create_plot_with_first_season(
    user_id: str, name: str, area_mu: float, soil_type: str, irrigation: str,
    notes: str, crop: str, started_on: str | None,
) -> dict[str, Any]:
    """一个业务操作只有一个提交点；第二次 INSERT 失败时地块也回滚。"""
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        plot = _insert_plot(conn, user_id, name, area_mu, soil_type, irrigation, notes)
        _insert_season(conn, user_id, plot["id"], crop, started_on, "")
        return plot


def get_plot(plot_id: str) -> dict[str, Any] | None:
    return _fetchone("SELECT * FROM plots WHERE id = ? AND deleted_at IS NULL", (plot_id,))


def list_plots(user_id: str, *, reference_date: str | None = None) -> list[dict[str, Any]]:
    """地块列表，附带作业记录条数与最近一次打药的安全期状态。

    安全期状态并进地块列表而不是单开接口：地块页和台账页都要用它，
    合并后前端只需一次请求、一个数据来源，不必维护两份可能不同步的状态。
    """
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT p.*,
                s.id AS season_id,
                s.crop AS season_crop,
                s.started_on AS season_started_on,
                s.ended_on AS season_ended_on,
                (
                    SELECT COUNT(*) FROM farm_records r
                    WHERE r.plot_id = p.id AND r.user_id=p.user_id AND r.deleted_at IS NULL
                ) AS record_count,
                (
                    SELECT COUNT(*) FROM farm_records r
                    WHERE r.season_id = s.id AND r.user_id=p.user_id AND r.deleted_at IS NULL
                ) AS season_record_count,
                (
                    SELECT COUNT(*) FROM farm_tasks t
                    WHERE t.plot_id = p.id AND t.user_id=p.user_id AND t.done_at IS NULL
                ) AS open_task_count
            FROM plots p
            LEFT JOIN plot_seasons s ON s.id = (
                SELECT s2.id FROM plot_seasons s2 WHERE s2.plot_id = p.id AND s2.user_id=p.user_id
                ORDER BY (s2.ended_on IS NULL) DESC, s2.started_on DESC, s2.id DESC LIMIT 1
            )
            WHERE p.user_id = ? AND p.deleted_at IS NULL
            ORDER BY p.updated_at DESC, p.id DESC
            """,
            (user_id,),
        ).fetchall()

    safety_by_plot = {
        item["plot_id"]: item
        for item in list_harvest_safety(
            user_id,
            reference_date=reference_date or datetime.now().date().isoformat(),
        )
    }
    plots = []
    for row in rows:
        plot = public_plot(dict(row))
        plot["harvest_safety"] = safety_by_plot.get(plot["id"])
        plots.append(plot)
    return plots


def count_plots(user_id: str) -> int:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS total FROM plots WHERE user_id = ? AND deleted_at IS NULL",
            (user_id,),
        ).fetchone()
    return int(row["total"]) if row else 0


def _update_plot_row(
    conn: sqlite3.Connection, plot_id: str, name: str, area_mu: float,
    soil_type: str, irrigation: str, notes: str,
) -> dict[str, Any]:
    conn.execute(
        """UPDATE plots SET name=?, area_mu=?, soil_type=?, irrigation=?, notes=?, updated_at=?
        WHERE id=? AND deleted_at IS NULL""",
        (name, area_mu, soil_type, irrigation, notes, now_iso(), plot_id),
    )
    row = conn.execute("SELECT * FROM plots WHERE id=? AND deleted_at IS NULL", (plot_id,)).fetchone()
    if row is None:
        raise not_found("地块不存在或已移入回收站。")
    return public_plot(dict(row))


def update_plot_with_active_season(
    plot_id: str, user_id: str, name: str, area_mu: float, soil_type: str,
    irrigation: str, notes: str, crop: str | None, started_on: str | None,
) -> dict[str, Any]:
    """兼容旧地块编辑：地块与当前茬次同改同回滚，不使用锁外的当前茬次快照。"""
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _check_plot_reference(conn, user_id, plot_id)
        plot = _update_plot_row(conn, plot_id, name, area_mu, soil_type, irrigation, notes)
        if crop:
            active = conn.execute("SELECT * FROM plot_seasons WHERE plot_id=? AND user_id=? AND ended_on IS NULL",
                                  (plot_id, user_id)).fetchone()
            if active:
                _update_season_row(conn, active["id"], crop, started_on, None, active["notes"])
        return plot


def delete_plot_with_records(
    plot_id: str, user_id: str | None = None, expected_revision: str | None = None,
) -> tuple[int, int]:
    from backend.app.repositories_trash import trash_plot
    impact = trash_plot(plot_id, user_id, expected_revision)
    return impact["record_count"], impact["task_count"]
