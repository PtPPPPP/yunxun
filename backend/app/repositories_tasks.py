import uuid
from typing import Any
from backend.app.core.database import get_connection
from backend.app.core.errors import not_found
from backend.app.core.time import now_iso
from backend.app.repositories_users import _fetchone
from backend.app.repositories_seasons import _check_plot_reference


FARM_TASK_SELECT = """
    SELECT t.*, COALESCE(p.name, '') AS plot_name
    FROM farm_tasks t
    LEFT JOIN plots p ON p.id = t.plot_id AND p.user_id=t.user_id
"""


def public_farm_task(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "is_demo": bool(record.get("is_demo", False)),
        "id": record["id"],
        "plot_id": record["plot_id"],
        "plot_name": record["plot_name"],
        "title": record["title"],
        "due_on": record["due_on"],
        "done": record["done_at"] is not None,
        "done_at": record["done_at"],
        "notes": record["notes"],
        "created_at": record["created_at"],
    }


def create_farm_task(
    user_id: str,
    plot_id: str | None,
    title: str,
    due_on: str,
    notes: str,
) -> dict[str, Any]:
    task_id = uuid.uuid4().hex
    created_at = now_iso()
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _check_plot_reference(conn, user_id, plot_id)
        conn.execute(
            """
            INSERT INTO farm_tasks (id, user_id, plot_id, title, due_on, done_at, notes, created_at)
            VALUES (?, ?, ?, ?, ?, NULL, ?, ?)
            """,
            (task_id, user_id, plot_id, title, due_on, notes, created_at),
        )
        row = conn.execute(FARM_TASK_SELECT + " WHERE t.id = ?", (task_id,)).fetchone()
    return public_farm_task(dict(row))


TASK_VISIBLE = (
    "(t.plot_id IS NULL OR EXISTS ("
    "SELECT 1 FROM plots p WHERE p.id=t.plot_id "
    "AND p.user_id=t.user_id AND p.deleted_at IS NULL))"
)


def get_farm_task(task_id: str) -> dict[str, Any] | None:
    return _fetchone(FARM_TASK_SELECT + " WHERE t.id = ? AND " + TASK_VISIBLE, (task_id,))


def list_open_farm_tasks(user_id: str) -> list[dict[str, Any]]:
    """未完成待办，按到期日升序；同一到期日再按创建时间保证顺序稳定。"""
    with get_connection() as conn:
        rows = conn.execute(
            FARM_TASK_SELECT + " WHERE t.user_id = ? AND " + TASK_VISIBLE
            + " AND t.done_at IS NULL ORDER BY t.due_on ASC, t.id ASC",
            (user_id,),
        ).fetchall()
    return [public_farm_task(dict(row)) for row in rows]


def list_recent_done_farm_tasks(user_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            FARM_TASK_SELECT + " WHERE t.user_id = ? AND " + TASK_VISIBLE
            + " AND t.done_at IS NOT NULL ORDER BY t.done_at DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
    return [public_farm_task(dict(row)) for row in rows]


def update_farm_task(
    task_id: str,
    plot_id: str | None,
    title: str,
    due_on: str,
    notes: str,
    done: bool,
) -> dict[str, Any]:
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute(FARM_TASK_SELECT + " WHERE t.id = ? AND " + TASK_VISIBLE, (task_id,)).fetchone()
        if current is None:
            raise not_found("待办事项不存在或已被删除。")
        _check_plot_reference(conn, current["user_id"], plot_id)
        # 只在完成状态真正变化时改写完成时间，避免每次保存都刷新「完成于」。
        was_done = current["done_at"] is not None
        done_at = current["done_at"] if was_done == done else (now_iso() if done else None)
        conn.execute(
            """
            UPDATE farm_tasks
            SET plot_id = ?, title = ?, due_on = ?, notes = ?, done_at = ?
            WHERE id = ?
            """,
            (plot_id, title, due_on, notes, done_at, task_id),
        )
        row = conn.execute(FARM_TASK_SELECT + " WHERE t.id = ?", (task_id,)).fetchone()
    return public_farm_task(dict(row))


def delete_farm_task(task_id: str) -> None:
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute(FARM_TASK_SELECT + " WHERE t.id=? AND " + TASK_VISIBLE, (task_id,)).fetchone():
            raise not_found("待办不存在或所属地块已移入回收站。")
        conn.execute("DELETE FROM farm_tasks WHERE id = ?", (task_id,))
