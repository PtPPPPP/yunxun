import sqlite3
import uuid
from datetime import date
from datetime import timedelta
from typing import Any
from fastapi import HTTPException
from backend.app.core.database import get_connection
from backend.app.core.errors import conflict
from backend.app.core.errors import not_found
from backend.app.core.time import now_iso
from backend.app.repositories_users import _fetchone
from backend.app.repositories_seasons import _check_plot_reference


def add_days(iso_date: str | None, days: int | None) -> str | None:
    """在农事日期上加天数；任一参数缺失或日期格式异常时返回 None。"""
    if not iso_date or days is None:
        return None
    try:
        base = date.fromisoformat(iso_date)
    except ValueError:
        return None
    return (base + timedelta(days=days)).isoformat()


FARM_RECORD_SELECT = """
    SELECT r.*, COALESCE(p.name, '') AS plot_name, COALESCE(s.crop, '') AS season_crop
    FROM farm_records r
    LEFT JOIN plots p ON p.id = r.plot_id AND p.user_id=r.user_id
    LEFT JOIN plot_seasons s ON s.id = r.season_id AND s.plot_id=r.plot_id AND s.user_id=r.user_id
"""


def public_farm_record(record: dict[str, Any]) -> dict[str, Any]:
    raw_cost = record["cost"]
    raw_yield = record["yield_kg"]
    raw_price = record["unit_price"]
    raw_safe_days = record["safe_days"]
    return {
        "is_demo": bool(record.get("is_demo", False)),
        "id": record["id"],
        "plot_id": record["plot_id"],
        "plot_name": record["plot_name"],
        "kind": record["kind"],
        "happened_on": record["happened_on"],
        "crop": record["crop"],
        "season_id": record["season_id"],
        "season_crop": record["season_crop"],
        "material": record["material"],
        "detail": record["detail"],
        "quantity": record["quantity"],
        "cost": None if raw_cost is None else float(raw_cost),
        "safe_days": None if raw_safe_days is None else int(raw_safe_days),
        # 最早安全采收日由施药日加安全间隔期推导，不冗余落库。
        "earliest_harvest_on": add_days(record["happened_on"], int(raw_safe_days))
        if record["kind"] == "打药" and raw_safe_days is not None else None,
        "yield_kg": None if raw_yield is None else float(raw_yield),
        "unit_price": None if raw_price is None else float(raw_price),
        "created_at": record["created_at"],
    }


def _resolve_record_season(
    conn: sqlite3.Connection, user_id: str, plot_id: str, season_id: str | None,
    happened_on: str, auto_select_season: bool,
) -> sqlite3.Row | None:
    """在台账写事务内选茬，避免并发改期后写入越界日期。"""
    _check_plot_reference(conn, user_id, plot_id)
    if season_id is not None:
        season = conn.execute(
            "SELECT * FROM plot_seasons WHERE id = ? AND plot_id = ? AND user_id = ?",
            (season_id, plot_id, user_id),
        ).fetchone()
        if season is None:
            raise conflict("关联茬次已变化，请刷新后重新选择。")
        if ((season["started_on"] and happened_on < season["started_on"])
                or (season["ended_on"] and happened_on > season["ended_on"])):
            raise HTTPException(status_code=422, detail="作业日期不在所选茬次的起止日期内。")
        return season
    if not auto_select_season:
        return None
    # 补录按作业日归茬。命中第二条时就需要农户选择。
    matches = conn.execute(
        """SELECT * FROM plot_seasons
           WHERE user_id = ? AND plot_id = ?
             AND (started_on IS NULL OR started_on <= ?)
             AND (ended_on IS NULL OR ended_on >= ?)
           LIMIT 2""",
        (user_id, plot_id, happened_on, happened_on),
    ).fetchall()
    if not matches:
        return None
    if len(matches) > 1 or not matches[0]["started_on"]:
        raise HTTPException(status_code=422, detail="无法按日期唯一确定茬次，请选择具体茬次或明确选择未归茬。")
    return matches[0]


def _record_season_and_crop(
    conn: sqlite3.Connection, user_id: str, plot_id: str, *,
    happened_on: str, season_id: str | None, auto_select_season: bool, crop: str,
) -> tuple[str | None, str]:
    season = _resolve_record_season(conn, user_id, plot_id, season_id, happened_on, auto_select_season)
    if season is None:
        return None, crop or ""
    return season["id"], crop or season["crop"]


def create_farm_record(
    user_id: str,
    plot_id: str,
    kind: str,
    happened_on: str,
    crop: str,
    detail: str,
    quantity: str,
    cost: float | None,
    material: str = "",
    safe_days: int | None = None,
    yield_kg: float | None = None,
    unit_price: float | None = None,
    season_id: str | None = None,
    record_id: str | None = None,
    auto_select_season: bool = False,
) -> dict[str, Any]:
    record_id = record_id or uuid.uuid4().hex
    created_at = now_iso()
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        season_id, crop = _record_season_and_crop(
            conn, user_id, plot_id, happened_on=happened_on, season_id=season_id,
            auto_select_season=auto_select_season, crop=crop,
        )
        conn.execute(
            """
            INSERT INTO farm_records
                (id, user_id, plot_id, kind, happened_on, crop, material, detail, quantity,
                 cost, safe_days, yield_kg, unit_price, season_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO NOTHING
            """,
            (
                record_id, user_id, plot_id, kind, happened_on, crop, material, detail, quantity,
                cost, safe_days, yield_kg, unit_price, season_id, created_at,
            ),
        )
        row = conn.execute(FARM_RECORD_SELECT + " WHERE r.id = ?", (record_id,)).fetchone()
        if row["deleted_at"] is not None:
            raise conflict("该次提交的台账已在回收站，请恢复已有台账，不要重复记账。")
        expected = dict(user_id=user_id, plot_id=plot_id, season_id=season_id, kind=kind,
                        happened_on=happened_on, crop=crop, detail=detail, quantity=quantity,
                        cost=cost, material=material, safe_days=safe_days, yield_kg=yield_kg, unit_price=unit_price)
        if any(row[key] != value for key, value in expected.items()):
            raise conflict("该次提交已保存且内容不同，请刷新台账后编辑已有记录。")
    return public_farm_record(dict(row))


RECORD_VISIBLE = (
    "r.deleted_at IS NULL AND EXISTS ("
    "SELECT 1 FROM plots p WHERE p.id=r.plot_id "
    "AND p.user_id=r.user_id AND p.deleted_at IS NULL)"
)


def get_farm_record(record_id: str) -> dict[str, Any] | None:
    return _fetchone(FARM_RECORD_SELECT + " WHERE r.id = ? AND " + RECORD_VISIBLE, (record_id,))


def update_farm_record(record_id: str, user_id: str, **values: Any) -> dict[str, Any]:
    """一次更新全部业务字段，保留记录 ID、用户和创建时间。"""
    columns = ("plot_id", "season_id", "kind", "happened_on", "crop", "detail", "quantity",
               "cost", "material", "safe_days", "yield_kg", "unit_price")
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        values["season_id"], values["crop"] = _record_season_and_crop(
            conn, user_id, values["plot_id"], happened_on=values["happened_on"],
            season_id=values["season_id"], auto_select_season=values.get("auto_select_season", False),
            crop=values["crop"],
        )
        try:
            result = conn.execute(
                "UPDATE farm_records SET " + ", ".join(f"{column} = ?" for column in columns)
                + " WHERE id = ? AND user_id = ? AND deleted_at IS NULL "
                + "AND EXISTS (SELECT 1 FROM plots p WHERE p.id=farm_records.plot_id AND p.deleted_at IS NULL)",
                tuple(values[column] for column in columns) + (record_id, user_id),
            )
        except sqlite3.IntegrityError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY:
                raise conflict("关联地块或茬次已变化，请刷新后重新选择。") from exc
            raise
        if result.rowcount == 0:
            raise not_found("农事记录不存在或已被删除。")
        row = conn.execute(FARM_RECORD_SELECT + " WHERE r.id = ?", (record_id,)).fetchone()
    return public_farm_record(dict(row))


ECONOMICS_SCOPES = {
    "all": "",
    "cost": "r.cost IS NOT NULL",
    "revenue": "r.kind = '采收' AND r.yield_kg IS NOT NULL AND r.unit_price IS NOT NULL",
    "missing_cost": "r.cost IS NULL",
    "incomplete_harvest": "r.kind = '采收' AND (r.yield_kg IS NULL OR r.unit_price IS NULL)",
}


def _farm_record_conditions(
    user_id: str, *, plot_id: str | None = None, season_id: str | None = None,
    kind: str | None = None, date_from: str | None = None, date_to: str | None = None,
    year: int | None = None, economics_scope: str = "all", data_scope: str = "all",
) -> tuple[list[str], list[Any]]:
    """统计与追溯台账共用同一组筛选条件；年度按作业日期划分。"""
    conditions = ["r.user_id = ?", RECORD_VISIBLE]
    params: list[Any] = [user_id]
    if data_scope != "all":
        conditions.append("r.is_demo = ?")
        params.append(int(data_scope == "demo"))
    for column, operator, value in (("plot_id", "=", plot_id), ("kind", "=", kind),
                                    ("happened_on", ">=", date_from), ("happened_on", "<=", date_to)):
        if value:
            conditions.append(f"r.{column} {operator} ?")
            params.append(value)
    if season_id == "unassigned":
        conditions.append("r.season_id IS NULL")
    elif season_id:
        conditions.append("r.season_id = ?")
        params.append(season_id)
    if year is not None:
        conditions.append("r.happened_on BETWEEN ? AND ?")
        params.extend([f"{year:04d}-01-01", f"{year:04d}-12-31"])
    scope_condition = ECONOMICS_SCOPES[economics_scope]
    if scope_condition:
        conditions.append(f"({scope_condition})")
    return conditions, params


def list_farm_records_page(
    user_id: str,
    *,
    plot_id: str | None = None,
    limit: int = 20,
    cursor: tuple[str, str] | None = None,
    kind: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    season_id: str | None = None,
    economics_scope: str = "all",
    year: int | None = None,
    data_scope: str = "all",
) -> tuple[list[dict[str, Any]], bool]:
    """按作业日期倒序翻页；游标复用 (happened_on, id)。"""
    conditions, params = _farm_record_conditions(
        user_id, plot_id=plot_id, kind=kind, date_from=date_from, date_to=date_to,
        season_id=season_id, economics_scope=economics_scope, year=year, data_scope=data_scope,
    )
    if cursor:
        conditions.append("(r.happened_on < ? OR (r.happened_on = ? AND r.id < ?))")
        params.extend([cursor[0], cursor[0], cursor[1]])
    params.append(limit + 1)
    with get_connection() as conn:
        rows = conn.execute(
            FARM_RECORD_SELECT + " WHERE " + " AND ".join(conditions)
            + " ORDER BY r.happened_on DESC, r.id DESC LIMIT ?",
            tuple(params),
        ).fetchall()
    has_more = len(rows) > limit
    return [public_farm_record(dict(row)) for row in rows[:limit]], has_more


def delete_farm_record(record_id: str, user_id: str | None = None) -> None:
    from backend.app.repositories_trash import trash_record
    trash_record(record_id, user_id)


def export_farm_records(user_id: str, **filters: Any) -> list[dict[str, Any]]:
    """单次读取全部匹配数据，不带分页；关联信息也必须属于本人及该地块。"""
    conditions, params = _farm_record_conditions(user_id, **filters)
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT r.*, p.name AS plot_name, s.crop AS season_crop,
                   s.started_on AS season_started_on, s.ended_on AS season_ended_on
            FROM farm_records r
            JOIN plots p ON p.id=r.plot_id AND p.user_id=r.user_id
            LEFT JOIN plot_seasons s ON s.id=r.season_id AND s.plot_id=r.plot_id AND s.user_id=r.user_id
            WHERE """ + " AND ".join(conditions)
            + " ORDER BY r.happened_on DESC, r.id DESC", tuple(params)).fetchall()
    return [dict(row) for row in rows]


def count_farm_records(user_id: str) -> int:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS total FROM farm_records r WHERE r.user_id = ? AND " + RECORD_VISIBLE,
            (user_id,),
        ).fetchone()
    return int(row["total"]) if row else 0
