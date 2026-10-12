"""Pipeline.process_bar — єдиний код-шлях для replay і live/paper (P2). Лише дані ≤ t (P3), без прихованого стану (P4)."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from core.config import ALL_STAGES, Config
from core.reasons import describe
from core.timeutil import TF_SECONDS, format_bar_time, ns_of
from data.barrier import barrier_check
from data.feed import HistoryFeed
from store.events import BarTrace, Event

FUNNEL_KEYS = ["bars", "near_level", "candidates", "trend_zone", "atr_gas", "sl_rr", "orders", "fills", "trades", "tp_sl"]
IMPLEMENTED_STAGES = ["S0", "S1"]    # S2+ додаються по мірі реалізації етапів
STAGE_TITLES = {"S0": "DATA", "S1": "LEVELS", "S2": "CTX", "S3": "SETUP", "S4": "PAPER", "S5": "RISK",
                "S6": "LIVE", "S7": "PATTERNS", "S8": "CALIB"}


@dataclass
class ModuleResult:
    stage: str
    module: str
    result: str                       # ok | rejected | error | info
    reason_code: str | None = None
    reason: str = ""
    inputs: dict = field(default_factory=dict)
    checks: list = field(default_factory=list)
    funnel: dict = field(default_factory=dict)      # внесок у воронку (S1+)
    level_rows: list = field(default_factory=list)  # S1: змінені рівні (для таблиці levels)
    level_events: list = field(default_factory=list)  # S1: події рівнів (level_events)


@dataclass
class StageCtx:
    symbol: str
    view: object
    barrier: object
    spec: object
    cfg: Config
    state: dict                       # кеші між барами (виводяться з даних ≤ t; результат від них не залежить)
    persist: bool


@dataclass
class BarResult:
    trace_id: str
    results: list[ModuleResult]
    funnel: dict
    htf_stale: bool
    order_allowed: bool               # у live наказ не пишемо при htf_stale (§2.1)


def accepted_next_from_store(store) -> list[str]:
    """Етапи, дозволені кнопкою «Прийняти етап» (runtime_flags.accepted_next)."""
    import json
    try:
        rows = store.query("SELECT value FROM runtime_flags WHERE key='accepted_next'")
        return json.loads(rows[0][0]) if rows else []
    except Exception:
        return []


def effective_stages(cfg: Config, accepted_next: list[str] | None = None) -> list[str]:
    st = list(cfg.stages_enabled) + list(accepted_next or [])
    return [s for s in ALL_STAGES if s in st and s in IMPLEMENTED_STAGES]


def s0_data(view, barrier, spec, cfg: Config) -> ModuleResult:
    """S0: дані прийшли цілими й узгодженими; HTF-бар'єр пройдено."""
    f, i = view.feed, view.i
    o, h, l, c = f.open[i], f.high[i], f.low[i], f.close[i]
    checks = []
    ohlc_ok = bool(h >= max(o, c) and l <= min(o, c) and h >= l and l > 0)
    checks.append({"name": "ohlc_sane", "value": [float(o), float(h), float(l), float(c)], "threshold": "h≥max(o,c), l≤min(o,c), l>0", "passed": ohlc_ok})
    gap_ok, gap_val = True, 0.0
    if i > 0:
        gap_val = (f.ns["M15"][i] - f.ns["M15"][i - 1]) / 1e9
        max_gap = max(cfg.get("data.max_gap_bars", 4) * TF_SECONDS["M15"], cfg.get("data.session_break_max_sec", 10800))
        prev = view.feed.df["M15"].index[i - 1]
        cur = view.t_open
        weekend = (prev.weekday() <= 5) and (prev.weekday() + (cur.floor("D") - prev.floor("D")).days >= 5)
        gap_ok = bool(gap_val <= max_gap or weekend)
    checks.append({"name": "no_large_gap", "value": gap_val, "threshold": f"≤ {cfg.get('data.max_gap_bars', 4)}·M15 або ≤ 3 год (перерва сесії), окрім вихідних", "passed": gap_ok})
    checks.append({"name": "htf_barrier", "value": "ok" if barrier.ok else barrier.detail,
                   "threshold": "H1 і D1 містять усі закриті бари", "passed": barrier.ok, "warmup": barrier.warmup})
    inputs = {"close": float(c), "spread_pts": int(f.spread[i]), "spread_pips": round(spec.points_to_pips(float(f.spread[i])), 2),
              "m15_bars": i + 1, "h1_closed": view.n_h1, "d1_closed": view.n_d1,
              "h1_last": format_bar_time(view.last_open("H1")) if view.n_h1 else None,
              "d1_last": format_bar_time(view.last_open("D1")) if view.n_d1 else None}
    if not barrier.ok:
        return ModuleResult("S0", "DATA", "error", "DATA_LAG", describe("DATA_LAG") + f" ({barrier.detail})", inputs, checks)
    if not ohlc_ok:
        return ModuleResult("S0", "DATA", "error", "DATA_INVALID", describe("DATA_INVALID"), inputs, checks)
    if not gap_ok:
        return ModuleResult("S0", "DATA", "rejected", "DATA_GAP", describe("DATA_GAP"), inputs, checks)
    return ModuleResult("S0", "DATA", "ok", None, "", inputs, checks)


def _s1(ctx: StageCtx) -> ModuleResult:
    from levels.stage import s1_levels
    return s1_levels(ctx)


STAGE_MODULES = {"S0": lambda ctx: s0_data(ctx.view, ctx.barrier, ctx.spec, ctx.cfg), "S1": _s1}


class Pipeline:
    def __init__(self, cfg: Config, sink, mode: str = "replay", variant: str = "base",
                 trace_level: str | None = None, stages: list[str] | None = None, clock=None):
        self.cfg, self.sink, self.mode, self.variant = cfg, sink, mode, variant
        self.trace_level = trace_level or cfg.trace_level
        self.stages = stages or effective_stages(cfg)
        self.clock = clock          # None → симульований годинник = час закриття бару (детермінізм replay)
        self.state: dict = {}

    def process_bar(self, symbol: str, feed: HistoryFeed, t, meta: dict | None = None) -> BarResult:
        i = feed.pos(t)
        view = feed.view(i)
        spec = self.cfg.symbols[symbol]
        bt = format_bar_time(view.t_open)
        trace_id = f"{symbol}|M15|{bt}"
        ts = self.clock() if self.clock else format_bar_time(view.tc)
        barrier = barrier_check(view)

        results: list[ModuleResult] = []
        for st in self.stages:
            fn = STAGE_MODULES.get(st)
            if fn is None:
                continue
            res = fn(StageCtx(symbol, view, barrier, spec, self.cfg, self.state, getattr(self.sink, "wants_levels", False)))
            if res.level_rows or res.level_events:
                self.sink.level_updates(self.variant, symbol, res.level_rows, res.level_events)
            results.append(res)
            if res.result in ("error", "rejected"):
                break                                      # воронка обривається на першому відсіві

        funnel = {k: 0 for k in FUNNEL_KEYS}
        funnel["bars"] = 1
        for r in results:
            for k, v in r.funnel.items():
                funnel[k] = v
        last = results[-1]
        stale = not barrier.ok

        for r in results:
            if self.trace_level == "full" or (self.trace_level == "setups" and r.result in ("error", "rejected")) \
                    or r.result == "error":
                self.sink.emit(Event(ts=ts, variant=self.variant, mode=self.mode, symbol=symbol, tf="M15", bar_time=bt,
                                     trace_id=trace_id, stage=r.stage, module=r.module, result=r.result,
                                     config_version=self.cfg.version, reason_code=r.reason_code, reason=r.reason,
                                     inputs=r.inputs, checks=r.checks))
        self.sink.trace(BarTrace(self.variant, self.mode, symbol, "M15", bt, trace_id, self.cfg.version, funnel,
                                 f"{last.stage}.{last.module}", last.result, last.reason_code,
                                 {"htf_stale": stale, **(meta or {})}))
        return BarResult(trace_id, results, funnel, stale, order_allowed=not stale)
