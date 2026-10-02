"""Читання артефактів для дашборда (лише SELECT). Нічого не рахує, окрім агрегацій поверх готових таблиць."""
from __future__ import annotations

import json

import pandas as pd

from store.sqlite import open_readonly


def q(db_path, sql: str, params=()) -> pd.DataFrame:
    con = open_readonly(db_path)
    if con is None:
        return pd.DataFrame()
    try:
        return pd.read_sql_query(sql, con, params=params)
    except Exception:
        return pd.DataFrame()
    finally:
        con.close()


def stage_status(db_path, stage: str) -> str:
    """⚪ не розпочато · 🟡 дані течуть · 🟢 автоперевірки зелені · ✅ прийнято."""
    if not q(db_path, "SELECT 1 FROM stage_acceptance WHERE stage=?", (stage,)).empty:
        return "✅ прийнято"
    res = q(db_path, "SELECT status FROM stage_check_results WHERE stage=? AND run_ts=(SELECT MAX(run_ts) FROM stage_check_results WHERE stage=?)", (stage, stage))
    if not res.empty and (res["status"] == "PASS").all():
        return "🟢 перевірки зелені"
    if stage == "S0" and not q(db_path, "SELECT 1 FROM bar_trace LIMIT 1").empty:
        return "🟡 дані течуть"
    if not q(db_path, "SELECT 1 FROM events WHERE stage=? LIMIT 1", (stage,)).empty:
        return "🟡 дані течуть"
    return "⚪ не розпочато"


def parse_json_col(df: pd.DataFrame, col: str):
    return [json.loads(x) if isinstance(x, str) and x else {} for x in df[col]]
