"""Параметри рівнів з конфіга (+ перевизначення для пісочниці Level Lab)."""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field

from core.config import Config, deep_merge


@dataclass(frozen=True)
class LevelParams:
    symbol: str
    pip: float
    point: float
    digits: int
    round_step: float
    eps_mode: str
    eps_atr_frac: float
    eps_min_pips: float
    eps_legacy_points: float
    fractal_k: dict
    min_hits: int
    near_miss_mult: float
    h1_weight: float
    round_bonus: float
    max_age_days: int
    max_strong: int
    confirm_hits: int
    cons_min_bars: int
    historical_days: int
    extremum_days: int
    wick_min_frac: float
    gap_min_atr_frac: float
    broken_ttl_days: int
    max_levels: int
    rank_window_atr: float
    min_sigma: float
    log_touch: dict
    weights: dict
    atr_n: int
    atr_lookback: int
    para_hi: float
    para_lo: float
    retouch_atr_frac: float = 0.15
    hits_cap: float = 8
    fb_cap: float = 3
    min_tradable: dict = field(default_factory=lambda: {"D1": 1, "H1": 2})
    use_h1: bool = True

    @classmethod
    def from_config(cls, cfg: Config, symbol: str, overrides: dict | None = None, use_h1: bool = True) -> "LevelParams":
        raw = cfg.raw
        if overrides:                                           # {"levels.eps_atr_frac": 0.05, ...}
            raw = copy.deepcopy(raw)
            for dotted, v in overrides.items():
                cur = raw
                parts = dotted.split(".")
                for p in parts[:-1]:
                    cur = cur.setdefault(p, {})
                cur[parts[-1]] = v
        lv, atr, sp = raw["levels"], raw["atr"], raw["symbols"][symbol]
        return cls(symbol=symbol, pip=sp["pip_size"], point=sp["point_size"], digits=sp["digits"],
                   round_step=float(sp.get("round_step", 0) or 0),
                   eps_mode=lv["eps_mode"], eps_atr_frac=lv["eps_atr_frac"], eps_min_pips=lv["eps_min_pips"],
                   eps_legacy_points=lv["eps_legacy_points"], fractal_k=dict(lv["fractal_k"]), min_hits=lv["min_hits"],
                   near_miss_mult=lv["near_miss_eps_mult"], h1_weight=lv["h1_weight"], round_bonus=lv["round_bonus"],
                   max_age_days=lv["max_age_days"], max_strong=lv["max_strong_near_price"],
                   confirm_hits=lv["confirm_hits"], cons_min_bars=lv["consolidation_min_bars"],
                   historical_days=lv["historical_days"], extremum_days=lv["extremum_days"],
                   wick_min_frac=lv["wick_min_frac"], gap_min_atr_frac=lv["gap_min_atr_frac"],
                   broken_ttl_days=lv["broken_ttl_days"], max_levels=lv["max_levels_per_layer"],
                   rank_window_atr=lv["rank_window_atr"], min_sigma=lv["min_sigma_tradable"],
                   log_touch=dict(lv["log_touch_events"]), weights=dict(lv["weights"]),
                   atr_n=atr["n_days"], atr_lookback=atr["lookback_max"], para_hi=atr["para_hi"], para_lo=atr["para_lo"],
                   retouch_atr_frac=lv.get("retouch_atr_frac", 0.15), hits_cap=lv.get("hits_cap", 8), fb_cap=lv.get("fb_cap", 3),
                   min_tradable=dict(lv.get("min_hits_tradable", {"D1": 1, "H1": 2})), use_h1=use_h1)

    def eps(self, atr_d: float | None) -> float:
        """ε у ціні. atr_frac: max(eps_min_pips·pip, eps_atr_frac·ATR_D); без ATR — мінімум."""
        floor = self.eps_min_pips * self.pip
        if self.eps_mode == "points_legacy":
            return self.eps_legacy_points * self.point
        if self.eps_mode == "fixed_pips" or atr_d is None or atr_d != atr_d:
            return floor
        return max(floor, self.eps_atr_frac * atr_d)

    def key(self) -> str:
        d = {k: getattr(self, k) for k in self.__dataclass_fields__}
        return json.dumps(d, sort_keys=True, default=str)
