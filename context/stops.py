"""Дистанція стопа δ (ціна) — потрібна S1 для зони близькості; повні правила SL — у S3."""
from __future__ import annotations

import math


def stop_distance(cfg, spec, price: float, atr_d: float | None = None) -> float:
    mode = cfg.get("risk.sl_mode", "fixed_pips")
    if mode == "percent":
        lo, hi = cfg.get("risk.sl_frac", [0.001, 0.002])
        raw = price * (lo + hi) / 2
        return math.ceil(raw / spec.pip_size - 1e-9) * spec.pip_size
    return spec.sl_fixed_pips * spec.pip_size          # fixed_pips (і запасний варіант для atr_fraction до S2)
