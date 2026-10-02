"""Синтетичні CSV у форматі EA — ЛИШЕ для тестів і демо без MT5 (не реальні котирування)."""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from core.timeutil import BAR_FMT
from data.resample import h1_to_d1

START_PRICE = {"EURUSD": 1.1500, "GBPJPY": 190.00, "XAUUSD": 2400.00}


def gen_m15(symbol: str, spec, start: str, end: str, seed: int = 7, sunday: bool = False) -> pd.DataFrame:
    rng = np.random.default_rng(seed + sum(map(ord, symbol)))
    days = pd.date_range(start, end, freq="D")
    stamps = []
    for d in days:
        if d.weekday() < 5:
            stamps += list(pd.date_range(d, d + pd.Timedelta(hours=23, minutes=45), freq="15min"))
        elif d.weekday() == 6 and sunday:
            stamps += list(pd.date_range(d + pd.Timedelta(hours=22), d + pd.Timedelta(hours=23, minutes=45), freq="15min"))
    idx = pd.DatetimeIndex(stamps, name="datetime")
    n = len(idx)
    p0 = START_PRICE.get(symbol, 100.0)
    step = spec.pip_size * 4
    rets = rng.normal(0, step, n)
    close = np.round(p0 + np.cumsum(rets), spec.digits)
    open_ = np.round(np.concatenate([[p0], close[:-1]]), spec.digits)
    wick_u = np.abs(rng.normal(0, step * 0.6, n))
    wick_d = np.abs(rng.normal(0, step * 0.6, n))
    high = np.round(np.maximum(open_, close) + wick_u, spec.digits)
    low = np.round(np.minimum(open_, close) - wick_d, spec.digits)
    spread = rng.integers(8, 25, n)
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close,
                         "tick_volume": rng.integers(50, 900, n), "spread": spread, "real_volume": 0}, index=idx)


def to_tf(m15: pd.DataFrame, tf: str) -> pd.DataFrame:
    rule = {"H1": "1h"}[tf]
    g = m15.groupby(m15.index.floor(rule)).agg({"open": "first", "high": "max", "low": "min", "close": "last",
                                                "tick_volume": "sum", "spread": "max", "real_volume": "sum"})
    g.index.name = "datetime"
    return g


def write_csv(df: pd.DataFrame, path: Path, digits: int):
    out = df.copy()
    out.insert(0, "datetime", out.index.strftime(BAR_FMT))
    for c in ["open", "high", "low", "close"]:
        out[c] = out[c].map(lambda v: f"{v:.{digits}f}")
    out.to_csv(path, index=False)


def generate(data_dir, cfg, symbols=None, start="2026-08-03", end="2026-09-30", seed=7, sunday=False):
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    for sym in symbols or ["EURUSD"]:
        spec = cfg.symbols[sym]
        m15 = gen_m15(sym, spec, start, end, seed, sunday)
        h1 = to_tf(m15, "H1")
        d1 = h1_to_d1(h1)
        write_csv(m15, data_dir / f"{sym}_M15.csv", spec.digits)
        write_csv(h1, data_dir / f"{sym}_H1.csv", spec.digits)
        write_csv(d1, data_dir / f"{sym}_D1.csv", spec.digits)


if __name__ == "__main__":
    from core.config import load_config
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data_in")
    ap.add_argument("--config", default="config/settings.yaml")
    ap.add_argument("--symbols", default="EURUSD,GBPJPY,XAUUSD")
    ap.add_argument("--start", default="2026-08-03")
    ap.add_argument("--end", default="2026-09-30")
    ap.add_argument("--sunday", action="store_true")
    a = ap.parse_args()
    generate(a.out, load_config(a.config), a.symbols.split(","), a.start, a.end, sunday=a.sunday)
    print("synthetic data written to", a.out)
