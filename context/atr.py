"""ATR_D (ТЗ §3.1, книга гл.4/9): розмір дня = High−Low; паранормальні дні вилучаються й замінюються сусідніми."""
from __future__ import annotations

import numpy as np


def atr_from_ranges(ranges, n: int = 5, lookback_max: int = 15, hi: float = 2.0, lo: float = 1 / 3, iters: int = 3) -> float:
    """ranges — розміри днів від найновішого до найстарішого (лише ЗАКРИТІ дні). Повертає ATR_D або nan."""
    cand = list(ranges[:lookback_max])
    if not cand:
        return float("nan")
    window, pool = cand[:n], cand[n:]
    for _ in range(iters):
        a0 = sum(window) / len(window)
        keep = [x for x in window if lo * a0 < x < hi * a0]
        if len(keep) == len(window):
            break
        need = len(window) - len(keep)
        repl, rest = [], []
        for x in pool:
            if need > len(repl) and lo * a0 < x < hi * a0:
                repl.append(x)
            else:
                rest.append(x)
        window, pool = keep + repl, rest
        if not window:
            return float("nan")
    return sum(window) / len(window)


def atr_d_series(high: np.ndarray, low: np.ndarray, n: int = 5, lookback_max: int = 15,
                 hi: float = 2.0, lo: float = 1 / 3) -> np.ndarray:
    """ATR_D на закритті кожного D1-бару i (включно з i). Причинно: використовує лише бари ≤ i."""
    r = (np.asarray(high, float) - np.asarray(low, float))
    out = np.full(len(r), np.nan)
    for i in range(len(r)):
        out[i] = atr_from_ranges(r[max(0, i - lookback_max + 1): i + 1][::-1].tolist(), n, lookback_max, hi, lo)
    return out
