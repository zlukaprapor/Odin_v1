"""Live-спостереження за файлами EA (S0): свіжість, нові бари, бар-бар'єр з таймаутом (ТЗ §2.1, §7.0)."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from core.timeutil import TF_SECONDS, format_bar_time, naive_to_epoch
from data.barrier import barrier_check
from data.feed import HistoryFeed
from data.loader import DataError, csv_path, read_csv
from data.resample import merge_sunday_into_monday
from pipeline.pipeline import Pipeline, accepted_next_from_store, effective_stages
from store.events import MultiSink, SqliteSink

TFS = ("M15", "H1", "D1")


@dataclass
class SymState:
    df: dict = field(default_factory=dict)
    mtime: dict = field(default_factory=dict)
    last_open: dict = field(default_factory=dict)
    processed_last: pd.Timestamp | None = None
    waiting: dict = field(default_factory=dict)    # open_ts → epoch, коли вперше побачили


class S0Live:
    """Один крок = опитування файлів → file_obs → process_bar для нових M15-барів (mode=paper: ордери не пишемо)."""

    def __init__(self, cfg, data_dir, store, symbols, mode="paper", variant="base", debounce_ms=None, sink=None):
        self.cfg, self.data_dir, self.store, self.symbols = cfg, Path(data_dir), store, symbols
        self.mode, self.variant = mode, variant
        self.debounce = cfg.get("data.debounce_ms", 700) if debounce_ms is None else debounce_ms
        self.timeout = cfg.get("data.barrier_timeout_sec", 20)
        self.sink = sink or MultiSink(SqliteSink(store, batch=1))
        self.pipe = Pipeline(cfg, self.sink, mode=mode, variant=variant, trace_level="full",
                             clock=lambda: format_bar_time(pd.Timestamp.now('UTC').tz_localize(None)))
        self.state = {s: SymState() for s in symbols}

    def _refresh(self, sym: str, now: float):
        st = self.state[sym]
        for tf in TFS:
            p = csv_path(self.data_dir, sym, tf)
            if not p.exists():
                continue
            mt = os.stat(p).st_mtime
            if st.mtime.get(tf) == mt:
                continue
            try:
                df = read_csv(p, self.cfg.get("data.retry_invalid_rows", 5), self.debounce)
            except DataError:
                continue                       # напівзаписаний файл — наступний крок спробує знову
            st.mtime[tf] = mt
            st.df[tf] = df
            lo = df.index[-1]
            if st.last_open.get(tf) != lo:
                first = tf not in st.last_open
                st.last_open[tf] = lo
                if not first:                  # перше зчитування — стартовий стан, не «подія оновлення»
                    delta = mt - naive_to_epoch(lo + pd.Timedelta(seconds=TF_SECONDS[tf]))
                    self.store.execute("INSERT INTO file_obs(symbol,tf,mtime_epoch,seen_epoch,last_bar_time,n_bars,delta_sec)"
                                       " VALUES(?,?,?,?,?,?,?)", (sym, tf, mt, now, format_bar_time(lo), len(df), delta))
                    self.store.commit()
                    if tf == "M15":
                        for ts in df.index[df.index > (st.processed_last or lo - pd.Timedelta(seconds=1))]:
                            st.waiting.setdefault(ts, now)
        if st.processed_last is None and "M15" in st.df:
            st.processed_last = st.df["M15"].index[-1]

    def step(self, now: float | None = None) -> int:
        now = time.time() if now is None else now
        self.pipe.stages = effective_stages(self.cfg, accepted_next_from_store(self.store))
        done = 0
        for sym in self.symbols:
            self._refresh(sym, now)
            st = self.state[sym]
            if not st.waiting or not all(tf in st.df for tf in TFS):
                continue
            d1, _ = merge_sunday_into_monday(st.df["D1"])
            feed = HistoryFeed(st.df["M15"], st.df["H1"], d1)
            for ts in sorted(st.waiting):
                first_seen = st.waiting[ts]
                ready = barrier_check(feed.view(feed.pos(ts))).ok
                if not ready and now - first_seen < self.timeout:
                    break                      # чекаємо HTF; наступні бари теж чекають (порядок)
                self.pipe.process_bar(sym, feed, ts, meta={"lag_sec": round(now - first_seen, 2), "live": True})
                st.processed_last = ts
                del st.waiting[ts]
                done += 1
        self.store.execute("INSERT OR REPLACE INTO runtime_flags VALUES('s0_live_heartbeat', ?, ?)", (str(now), ""))
        self.store.commit()
        return done
