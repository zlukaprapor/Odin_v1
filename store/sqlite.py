"""SQLite, схема v2 (ТЗ §4.2). Усі таблиці мають колонку variant. WAL — щоб дашборд читав під час запису."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 2

DDL = """
CREATE TABLE IF NOT EXISTS schema_meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, variant TEXT, mode TEXT, symbol TEXT, tf TEXT,
  bar_time TEXT, trace_id TEXT, setup_id TEXT, stage TEXT, module TEXT, result TEXT,
  reason_code TEXT, reason TEXT, config_version TEXT, inputs_json TEXT, checks_json TEXT);
CREATE INDEX IF NOT EXISTS ix_events_trace ON events(trace_id);
CREATE INDEX IF NOT EXISTS ix_events_stage ON events(stage, id);
CREATE TABLE IF NOT EXISTS bar_trace(
  variant TEXT, mode TEXT, symbol TEXT, tf TEXT, bar_time TEXT, trace_id TEXT, config_version TEXT,
  funnel_json TEXT, last_module TEXT, last_result TEXT, last_reason_code TEXT,
  meta_json TEXT,                       -- недетерміноване (lag, htf_stale): не входить у порівняння replay↔live
  PRIMARY KEY(variant, mode, symbol, tf, bar_time));
CREATE TABLE IF NOT EXISTS levels(
  id INTEGER PRIMARY KEY AUTOINCREMENT, variant TEXT, symbol TEXT, layer TEXT, price REAL, type TEXT,
  sigma REAL, hits INTEGER, created_bar TEXT, status TEXT, features_json TEXT);
CREATE TABLE IF NOT EXISTS level_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, variant TEXT, symbol TEXT, level_id INTEGER, bar_time TEXT,
  event TEXT, details_json TEXT);
CREATE TABLE IF NOT EXISTS setups(
  setup_id TEXT PRIMARY KEY, variant TEXT, symbol TEXT, bar_time TEXT, pattern TEXT, direction INTEGER,
  level_id INTEGER, state TEXT, config_version TEXT, features_json TEXT);
CREATE TABLE IF NOT EXISTS orders(
  order_id TEXT PRIMARY KEY, variant TEXT, mode TEXT, setup_id TEXT, symbol TEXT, order_type TEXT,
  direction INTEGER, entry REAL, sl REAL, tp REAL, valid_until TEXT, state TEXT, created_bar TEXT,
  filled_bar TEXT, config_version TEXT);
CREATE TABLE IF NOT EXISTS trades(
  trade_id TEXT PRIMARY KEY, variant TEXT, mode TEXT, order_id TEXT, symbol TEXT, direction INTEGER,
  entry REAL, exit REAL, sl REAL, tp REAL, opened_bar TEXT, closed_bar TEXT, exit_reason TEXT,
  r REAL, mae_r REAL, mfe_r REAL, bars_held INTEGER, features_json TEXT, config_version TEXT);
CREATE TABLE IF NOT EXISTS daily_risk(
  variant TEXT, day TEXT, pnl_r REAL, trades INTEGER, risk_used_pct REAL, PRIMARY KEY(variant, day));
CREATE TABLE IF NOT EXISTS consecutive_losses(
  variant TEXT, day TEXT, count INTEGER, PRIMARY KEY(variant, day));
CREATE TABLE IF NOT EXISTS runtime_flags(key TEXT PRIMARY KEY, value TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS symbol_mode(symbol TEXT PRIMARY KEY, mode TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS config_versions(version TEXT PRIMARY KEY, ts TEXT, config_name TEXT, yaml_text TEXT);
CREATE TABLE IF NOT EXISTS labels(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, variant TEXT, symbol TEXT, target_type TEXT,
  target_id TEXT, label TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS stage_checks(          -- ручні перевірки (M) з вкладки етапу
  stage TEXT, check_id TEXT, status TEXT, note TEXT, ts TEXT, PRIMARY KEY(stage, check_id));
CREATE TABLE IF NOT EXISTS stage_check_results(   -- результати автоперевірок (A), пише stage_check
  run_ts TEXT, stage TEXT, check_id TEXT, name TEXT, kind TEXT, status TEXT, value TEXT,
  threshold TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS ix_scr ON stage_check_results(stage, run_ts);
CREATE TABLE IF NOT EXISTS stage_acceptance(
  stage TEXT PRIMARY KEY, ts TEXT, config_version TEXT, commit_hash TEXT);
CREATE TABLE IF NOT EXISTS file_obs(              -- спостереження watcher-а за файлами EA (свіжість)
  id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, tf TEXT, mtime_epoch REAL, seen_epoch REAL,
  last_bar_time TEXT, n_bars INTEGER, delta_sec REAL);
"""


class Store:
    def __init__(self, path: str | Path = ":memory:"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(self.path, timeout=30)
        self.con.row_factory = sqlite3.Row
        if self.path != ":memory:":
            self.con.execute("PRAGMA journal_mode=WAL")
            self.con.execute("PRAGMA synchronous=NORMAL")
        self.con.executescript(DDL)
        self._migrate()
        self.con.execute("INSERT OR REPLACE INTO schema_meta VALUES('schema_version', ?)", (str(SCHEMA_VERSION),))
        self.con.commit()

    MIGRATIONS = [  # (таблиця, колонка, тип) — додаються до існуючих БД без втрати даних
        ("levels", "uid", "TEXT"), ("levels", "origin_bar", "TEXT"), ("levels", "ended_bar", "TEXT"),
        ("levels", "kind", "TEXT"), ("levels", "tags", "TEXT"),
        ("level_events", "level_uid", "TEXT"), ("level_events", "layer", "TEXT"),
    ]
    INDEXES = [
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_levels_uid ON levels(variant, symbol, uid)",
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_level_events ON level_events(variant, symbol, level_uid, bar_time, event)",
        "CREATE INDEX IF NOT EXISTS ix_levels_sym ON levels(symbol, layer, status)",
        "CREATE INDEX IF NOT EXISTS ix_level_events_t ON level_events(symbol, bar_time)",
    ]

    def _migrate(self):
        for table, col, typ in self.MIGRATIONS:
            cols = {r[1] for r in self.con.execute(f"PRAGMA table_info({table})")}
            if col not in cols:
                self.con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        for ddl in self.INDEXES:
            self.con.execute(ddl)
        self.con.commit()

    def execute(self, sql, params=()):
        return self.con.execute(sql, params)

    def executemany(self, sql, rows):
        self.con.executemany(sql, rows)

    def query(self, sql, params=()) -> list[sqlite3.Row]:
        return self.con.execute(sql, params).fetchall()

    def commit(self):
        self.con.commit()

    def close(self):
        self.con.commit()
        self.con.close()


def open_readonly(path: str | Path) -> sqlite3.Connection | None:
    """Для дашборда: читає лише артефакти. None, якщо БД ще немає."""
    p = Path(path)
    if not p.exists():
        return None
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=30)
    con.row_factory = sqlite3.Row
    return con
