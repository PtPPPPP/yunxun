import json
import sqlite3
import uuid
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import HTTPException

from backend.app.core.database import get_connection
from backend.app.core.errors import AppError, ErrorCode, conflict, not_found
from backend.app.core.time import now_iso, now_utc  # 保留原导入入口的兼容性。
from backend.app.repositories_economics import (
    _economics_row,
    list_farm_record_years,
    list_harvest_safety,
    read_economics_summary,
    summarize_farm_economics,
)
from backend.app.repositories_plots import (
    _insert_plot,
    _update_plot_row,
    count_plots,
    create_plot,
    create_plot_with_first_season,
    delete_plot_with_records,
    get_plot,
    list_plots,
    public_plot,
    update_plot_with_active_season,
)
from backend.app.repositories_records import (
    ECONOMICS_SCOPES,
    FARM_RECORD_SELECT,
    RECORD_VISIBLE,
    _farm_record_conditions,
    _resolve_record_season,
    add_days,
    count_farm_records,
    create_farm_record,
    delete_farm_record,
    export_farm_records,
    get_farm_record,
    list_farm_records_page,
    public_farm_record,
    update_farm_record,
)
from backend.app.repositories_seasons import (
    SEASON_VISIBLE,
    _check_plot_reference,
    _insert_season,
    _update_season_row,
    _validate_season_record_dates,
    create_season,
    delete_season,
    get_active_season,
    get_season,
    list_seasons,
    public_season,
    update_season,
)
from backend.app.repositories_tasks import (
    FARM_TASK_SELECT,
    TASK_VISIBLE,
    create_farm_task,
    delete_farm_task,
    get_farm_task,
    list_open_farm_tasks,
    list_recent_done_farm_tasks,
    public_farm_task,
    update_farm_task,
)
from backend.app.repositories_tools import (
    count_tool_records_by_kind,
    create_tool_record,
    list_tool_records_page,
    public_tool_record,
    summarize_tool_records,
)
from backend.app.repositories_users import (
    _fetchone,
    cleanup_expired_tokens,
    create_auth_token,
    create_user,
    delete_auth_token,
    get_user_by_id,
    get_user_by_token_hash,
    get_user_by_username,
    public_user,
    update_user_profile,
    upgrade_guest_account,
)
