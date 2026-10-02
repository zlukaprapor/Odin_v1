"""Консольний лог за етапами (ТЗ §4.5). Читає ті самі events/bar_trace, що й дашборд; працює без Streamlit.
  python -m tools.live_console --follow [--symbols EURUSD,GBPJPY] [--stages S0,S1] [--level funnel|setups|full]
  python -m tools.live_console --replay 2026.09.10..2026.09.17 --speed 50      # speed = барів/с"""
from __future__ import annotations

import argparse
import json
import sys
import time

from core.config import load_config
from pipeline.pipeline import FUNNEL_KEYS, STAGE_TITLES
from store.sqlite import open_readonly
from tools.common import resolve_config, resolve_path

COL = {"ok": "\033[32m", "rejected": "\033[33m", "error": "\033[31m", "info": "\033[90m"}
END = "\033[0m"


def _fmt_stage(stage: str, ev: dict, meta: dict) -> str:
    title = STAGE_TITLES.get(stage, stage)
    inp = json.loads(ev["inputs_json"] or "{}")
    if stage == "S0":
        lag = meta.get("lag_sec")
        parts = [f"lag={lag:.1f}s" if lag is not None else None,
                 "htf=" + ("STALE" if meta.get("htf_stale") else "ok"),
                 f"sp={inp.get('spread_pips')}p" if inp.get("spread_pips") is not None else None]
        body = " ".join(p for p in parts if p)
    else:
        body = " ".join(f"{k}={v}" for k, v in list(inp.items())[:5])
    if ev["reason_code"]:
        body += f"  ✘ {ev['reason_code']} ({ev['reason']})"
    return f"S{stage[1:]} {title:<8} {ev['result']:<8} {body}".rstrip()


def render_bar(con, bt, stages: list[str], color=True, level="full") -> list[str]:
    meta = json.loads(bt["meta_json"] or "{}")
    evs = {r["stage"]: r for r in con.execute(
        "SELECT * FROM events WHERE trace_id=? AND variant=? AND mode=? ORDER BY id", (bt["trace_id"], bt["variant"], bt["mode"]))}
    hhmm = bt["bar_time"].split("T")[1]
    head = f"{hhmm} {bt['symbol']} {bt['tf']}"
    lines = []
    funnel = json.loads(bt["funnel_json"])
    if level == "funnel":
        return [f"{head} | " + " → ".join(f"{k} {funnel[k]}" for k in FUNNEL_KEYS if k in funnel)
                + f" | {bt['last_module']} {bt['last_result']}" + (f" {bt['last_reason_code']}" if bt["last_reason_code"] else "")]
    first = True
    for st in stages:
        ev = evs.get(st)
        if ev is None:
            if level == "full":
                continue
            # setups: показуємо лише етапи з подіями; для «чистого» бару — один підсумковий рядок
            continue
        txt = _fmt_stage(st, ev, meta)
        if color:
            txt = f"{COL.get(ev['result'], '')}{txt}{END}"
        lines.append(f"{head if first else ' ' * len(head)} | {txt}")
        first = False
    if not lines:
        ok = f"{bt['last_module']} {bt['last_result']}"
        lines.append(f"{head} | {COL['ok'] if color else ''}{ok}{END if color else ''}"
                     + (f" {bt['last_reason_code']}" if bt["last_reason_code"] else ""))
    lines.append(" " * len(head) + " | воронка: " + " → ".join(f"{k} {funnel[k]}" for k in FUNNEL_KEYS if k in funnel))
    return lines


def _query(con, symbols, mode_filter, after_rowid=None, date_range=None):
    sql, args = "SELECT rowid, * FROM bar_trace WHERE 1=1", []
    if symbols:
        sql += f" AND symbol IN ({','.join('?' * len(symbols))})"
        args += symbols
    if mode_filter:
        sql += " AND mode=?"
        args.append(mode_filter)
    if after_rowid is not None:
        sql += " AND rowid>?"
        args.append(after_rowid)
    if date_range:
        sql += " AND bar_time>=? AND bar_time<?"
        args += list(date_range)
    return con.execute(sql + " ORDER BY bar_time, symbol", args).fetchall()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols")
    ap.add_argument("--stages")
    ap.add_argument("--level", choices=["funnel", "setups", "full"], default="full")
    ap.add_argument("--follow", action="store_true")
    ap.add_argument("--replay", help="ДАТА..ДАТА (напр. 2026.09.10..2026.09.17) — програти збережені бари")
    ap.add_argument("--speed", type=float, default=0, help="барів/с у --replay (0 = без пауз)")
    ap.add_argument("--mode", help="фільтр режиму: replay|paper|live")
    ap.add_argument("--db")
    ap.add_argument("--config", default="base")
    ap.add_argument("--no-color", action="store_true")
    ap.add_argument("--max", type=int, default=0, help="зупинитись після N барів (для тестів)")
    a = ap.parse_args(argv)
    cfg = load_config(resolve_config(a.config))
    con = open_readonly(resolve_path(a.db or cfg.get("paths.db")))
    if con is None:
        print("БД ще не створена: спершу запустіть replay_cli або live-цикл", file=sys.stderr)
        return 2
    stages = a.stages.split(",") if a.stages else cfg.stages_enabled
    symbols = a.symbols.split(",") if a.symbols else None
    color = (not a.no_color) and sys.stdout.isatty()
    n = 0
    if a.replay:
        d0, d1 = a.replay.split("..")
        for bt in _query(con, symbols, a.mode, date_range=(d0, d1 + "~")):
            print("\n".join(render_bar(con, bt, stages, color, a.level)))
            n += 1
            if a.speed:
                time.sleep(1.0 / a.speed)
            if a.max and n >= a.max:
                break
        return 0
    last = 0
    while True:
        for bt in _query(con, symbols, a.mode, after_rowid=last):
            print("\n".join(render_bar(con, bt, stages, color, a.level)), flush=True)
            last = max(last, bt["rowid"])
            n += 1
        if not a.follow or (a.max and n >= a.max):
            return 0
        time.sleep(1.0)


if __name__ == "__main__":
    raise SystemExit(main())
