"""Replay: бар-за-баром по історії тим самим Pipeline.process_bar (бектест = replay, P2)."""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from core.config import Config
from data.feed import HistoryFeed
from data.loader import load_symbol
from data.resample import merge_sunday_into_monday
from data.validator import validate_symbol
from pipeline.pipeline import Pipeline, accepted_next_from_store, effective_stages
from store.events import JsonlSink, MultiSink, SqliteSink
from store.sqlite import Store


@dataclass
class ReplayStats:
    symbol: str
    bars: int
    errors: int
    elapsed_sec: float
    d1_sunday_merges: int
    warnings: list


def build_feed(cfg: Config, symbol: str, data_dir, validate=True, retries=1, debounce_ms=0):
    """Завантаження + fail-fast валідація + злиття неділі. Повертає (feed, merges, warnings)."""
    data = load_symbol(data_dir, symbol, retries, debounce_ms)
    warns = []
    if validate:
        rep = validate_symbol(data_dir, symbol, cfg.symbols[symbol], cfg.get("data.d1_match_min_ratio", 0.995),
                              cfg.get("data.max_gap_bars", 4), data=data)
        for r in rep.values():
            r.raise_if_errors()
            warns += [f"{r.tf}:{i.code}:{i.message}({i.count})" for i in r.issues if i.level == "warn"]
    d1, merges = merge_sunday_into_monday(data.d1)
    return HistoryFeed(data.m15, data.h1, d1), merges, warns


def register_config(store: Store, cfg: Config):
    text = Path(cfg.path).read_text(encoding="utf-8") if cfg.path else ""
    store.execute("INSERT OR IGNORE INTO config_versions VALUES(?,?,?,?)",
                  (cfg.version, "", cfg.raw["meta"].get("config_name", "base"), text))


def run_replay(cfg: Config, symbol: str, data_dir, store: Store, date_from=None, date_to=None, variant="base",
               stages=None, trace_level="setups", logs_dir=None, validate=True) -> ReplayStats:
    t0 = time.perf_counter()
    feed, merges, warns = build_feed(cfg, symbol, data_dir, validate)
    register_config(store, cfg)
    sinks = [SqliteSink(store)]
    if logs_dir:
        sinks.append(JsonlSink(logs_dir))
    sink = MultiSink(*sinks)
    stages = stages or effective_stages(cfg, accepted_next_from_store(store))
    if "S1" in stages:                         # replay перераховує рівні з початку історії → старі рядки цього варіанту стираємо
        store.execute("DELETE FROM levels WHERE variant=? AND symbol=?", (variant, symbol))
        store.execute("DELETE FROM level_events WHERE variant=? AND symbol=?", (variant, symbol))
        store.commit()
    pipe = Pipeline(cfg, sink, mode="replay", variant=variant, trace_level=trace_level, stages=stages)
    idx = feed.df["M15"].index
    lo = 0 if date_from is None else int(idx.searchsorted(pd.Timestamp(date_from), side="left"))
    hi = len(idx) if date_to is None else int(idx.searchsorted(pd.Timestamp(date_to) + pd.Timedelta(days=1), side="left"))
    errors = 0
    for i in range(lo, hi):
        r = pipe.process_bar(symbol, feed, idx[i])
        errors += any(m.result == "error" for m in r.results)
    sink.flush()
    return ReplayStats(symbol, hi - lo, errors, time.perf_counter() - t0, len(merges), warns)
