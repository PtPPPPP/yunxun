import sqlite3
from datetime import date
from typing import Any
from backend.app.core.database import get_connection
from backend.app.repositories_records import _farm_record_conditions, add_days


def list_harvest_safety(user_id: str, *, reference_date: str) -> list[dict[str, Any]]:
    """按地块汇总截至查询日已登记的间隔期，取约束最晚的一条。

    提醒保守覆盖同一地块的全部茬次和作物，换茬或改作物不会解除尚未到期的
    提醒；未归茬记录也参与。这里只计算用户填入的天数，不判断标签合规性。
    """
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT plot_id, plot_name, material, happened_on, safe_days FROM (
                SELECT
                    r.plot_id AS plot_id,
                    p.name AS plot_name,
                    r.material AS material,
                    r.happened_on AS happened_on,
                    r.safe_days AS safe_days,
                    ROW_NUMBER() OVER (
                        PARTITION BY r.plot_id
                        ORDER BY date(r.happened_on, '+' || r.safe_days || ' days') DESC,
                                 r.happened_on DESC, r.id DESC
                    ) AS row_number
                FROM farm_records r
                JOIN plots p ON p.id = r.plot_id
                WHERE r.user_id = ? AND r.deleted_at IS NULL AND p.deleted_at IS NULL
                    AND p.user_id=r.user_id AND r.kind = '打药' AND r.safe_days IS NOT NULL
                    AND r.happened_on <= ?
            )
            WHERE row_number = 1
            ORDER BY happened_on DESC
            """,
            (user_id, reference_date),
        ).fetchall()

    try:
        today = date.fromisoformat(reference_date)
    except ValueError:
        return []

    safety: list[dict[str, Any]] = []
    for row in rows:
        safe_days = int(row["safe_days"])
        earliest = add_days(row["happened_on"], safe_days)
        days_remaining = None
        if earliest:
            days_remaining = (date.fromisoformat(earliest) - today).days
        safety.append(
            {
                "plot_id": row["plot_id"],
                "plot_name": row["plot_name"],
                "material": row["material"],
                "happened_on": row["happened_on"],
                "safe_days": safe_days,
                "earliest_harvest_on": earliest,
                "days_remaining": days_remaining,
                "in_safe_window": days_remaining is not None and days_remaining > 0,
            }
        )
    return safety


def _economics_row(row: dict[str, Any]) -> dict[str, Any]:
    area = float(row["area_mu"])
    total_cost = float(row["total_cost"])
    total_yield = float(row["total_yield_kg"])
    total_revenue = float(row["total_revenue"])
    return {
        "is_demo": bool(row.get("is_demo", False)),
        "season_id": row["season_id"],
        "plot_id": row["plot_id"],
        "plot_name": row["plot_name"],
        "crop": row["crop"],
        "started_on": row["started_on"],
        "ended_on": row["ended_on"],
        "area_mu": area,
        "record_count": int(row["record_count"]),
        **{name: int(row[name]) for name in (
            "recorded_cost_count", "missing_cost_count", "harvest_count", "complete_harvest_count",
            "incomplete_harvest_count", "recorded_yield_count",
        )},
        "total_cost": round(total_cost, 2),
        "total_yield_kg": round(total_yield, 2),
        "total_revenue": round(total_revenue, 2),
        "net_revenue": round(total_revenue - total_cost, 2),
        "cost_per_mu": round(total_cost / area, 2) if area > 0 else None,
        "yield_per_mu": round(total_yield / area, 2) if area > 0 else None,
        "revenue_per_mu": round(total_revenue / area, 2) if area > 0 else None,
        "net_per_mu": round((total_revenue - total_cost) / area, 2) if area > 0 else None,
    }


def _select_economics_rows(
    conn: sqlite3.Connection, user_id: str, *, plot_id: str | None, season_id: str | None,
    year: int | None, data_scope: str,
) -> list[dict[str, Any]]:
    conditions, params = _farm_record_conditions(
        user_id, plot_id=plot_id, season_id=season_id, year=year, data_scope=data_scope,
    )
    filtered_records_sql = (
        f"WITH filtered_records AS (SELECT r.* FROM farm_records r "
        f"WHERE {' AND '.join(conditions)})"
    )
    season_conditions = ["s.user_id = ?", "p.deleted_at IS NULL"]
    season_params: list[Any] = [user_id]
    if plot_id:
        season_conditions.append("s.plot_id = ?")
        season_params.append(plot_id)
    if season_id:
        season_conditions.append("s.id = ?")
        season_params.append(season_id)
    if data_scope != "all":
        # 有匹配台账就显示这茬；只有空茬次才需要看茬次本身的来源。
        season_conditions.append("(r.season_id IS NOT NULL OR s.is_demo = ?)")
        season_params.append(int(data_scope == "demo"))
    # 按年查看时略过空茬次，单独选中的茬次仍显示零条记录。
    having_records = "HAVING COUNT(r.id) > 0" if year is not None and not season_id else ""
    # LEFT JOIN 的空行不计入缺失数。0 是有效填写值，只有 NULL 才是未填。
    totals_sql = """
        COUNT(r.cost) AS recorded_cost_count,
        SUM(CASE WHEN r.id IS NOT NULL AND r.cost IS NULL THEN 1 ELSE 0 END) AS missing_cost_count,
        SUM(CASE WHEN r.kind = '采收' THEN 1 ELSE 0 END) AS harvest_count,
        SUM(CASE WHEN r.kind = '采收' AND r.yield_kg IS NOT NULL AND r.unit_price IS NOT NULL
             THEN 1 ELSE 0 END) AS complete_harvest_count,
        SUM(CASE WHEN r.kind = '采收' AND (r.yield_kg IS NULL OR r.unit_price IS NULL)
             THEN 1 ELSE 0 END) AS incomplete_harvest_count,
        SUM(CASE WHEN r.kind = '采收' AND r.yield_kg IS NOT NULL THEN 1 ELSE 0 END) AS recorded_yield_count,
        COUNT(r.id) AS record_count,
        COALESCE(SUM(r.cost), 0) AS total_cost,
        COALESCE(SUM(CASE WHEN r.kind = '采收' THEN r.yield_kg END), 0) AS total_yield_kg,
        COALESCE(SUM(CASE WHEN r.kind = '采收' THEN r.yield_kg * r.unit_price END), 0) AS total_revenue
    """
    assigned_sql = f"""{filtered_records_sql}
        SELECT
            s.id AS season_id,
            s.is_demo AS is_demo,
            s.crop AS crop,
            s.started_on AS started_on,
            s.ended_on AS ended_on,
            p.id AS plot_id,
            p.name AS plot_name,
            p.area_mu AS area_mu,
            {totals_sql}
        FROM plot_seasons s
        JOIN plots p ON p.id = s.plot_id AND p.user_id = s.user_id
        LEFT JOIN filtered_records r ON r.season_id = s.id AND r.plot_id = p.id
        WHERE {' AND '.join(season_conditions)}
        GROUP BY s.id, s.crop, s.started_on, s.ended_on, p.id, p.name, p.area_mu
        {having_records}
        ORDER BY s.started_on DESC, s.id DESC
    """
    unassigned_sql = f"""{filtered_records_sql}
        SELECT
            NULL AS season_id,
            p.is_demo AS is_demo,
            '' AS crop,
            NULL AS started_on,
            NULL AS ended_on,
            p.id AS plot_id,
            p.name AS plot_name,
            p.area_mu AS area_mu,
            {totals_sql}
        FROM filtered_records r
        JOIN plots p ON p.id = r.plot_id AND p.user_id = r.user_id
        WHERE r.season_id IS NULL
        GROUP BY p.id, p.name, p.area_mu
        ORDER BY p.name ASC
    """

    rows = []
    if season_id != "unassigned":
        rows.extend(conn.execute(assigned_sql, params + season_params))
    if not season_id or season_id == "unassigned":
        rows.extend(conn.execute(unassigned_sql, params))
    return [_economics_row(dict(row)) for row in rows]


def _select_record_years(conn: sqlite3.Connection, user_id: str, data_scope: str) -> list[int]:
    # 年份选项覆盖该用户、该来源下的全部可见作业，切换地块时仍能选择原来的年份。
    conditions, params = _farm_record_conditions(user_id, data_scope=data_scope)
    rows = conn.execute(
        f"""SELECT DISTINCT CAST(substr(r.happened_on, 1, 4) AS INTEGER) AS year
            FROM farm_records r
            WHERE {' AND '.join(conditions)}
            ORDER BY year DESC""",
        params,
    ).fetchall()
    return [row["year"] for row in rows if 1 <= row["year"] <= 9999]


def summarize_farm_economics(
    user_id: str, *, plot_id: str | None = None, season_id: str | None = None,
    year: int | None = None, data_scope: str = "all",
) -> list[dict[str, Any]]:
    with get_connection() as conn:
        conn.execute("BEGIN")
        return _select_economics_rows(conn, user_id, plot_id=plot_id, season_id=season_id,
                                      year=year, data_scope=data_scope)


def list_farm_record_years(user_id: str, data_scope: str = "all") -> list[int]:
    with get_connection() as conn:
        return _select_record_years(conn, user_id, data_scope)


def read_economics_summary(
    user_id: str, *, plot_id: str | None, season_id: str | None, year: int | None, data_scope: str,
) -> dict[str, Any]:
    with get_connection() as conn:
        # 改作业日期会同时影响金额和年份选项，两者要读同一份台账。
        conn.execute("BEGIN")
        rows = _select_economics_rows(conn, user_id, plot_id=plot_id, season_id=season_id,
                                      year=year, data_scope=data_scope)
        years = _select_record_years(conn, user_id, data_scope)
    return {"plots": rows, "available_years": years, "year_basis": "happened_on"}
