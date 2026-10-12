"""Сила σ(L) (ТЗ §3.2). Усі ваги — у конфігу; розклад по складових показується в Level Lab."""
from __future__ import annotations

PRIORITY = ["trend_break", "mirror", "historical", "fb_formed", "limit", "consolidation", "paranormal", "gap", "keypoint"]
WEAK = {"keypoint", "limit", "consolidation", "paranormal", "gap"}


def is_round(price: float, step: float, eps: float) -> bool:
    if step <= 0:
        return False
    r = price % step
    return min(r, step - r) <= eps


def sigma_parts(lv, P, eps: float) -> dict:
    """Складові σ для одного рівня БЕЗ міжшарового множника (він залежить від іншого шару, див. book.ranked)."""
    W = P.weights
    extra = sum(W["tag_extra_frac"] * W[t] for t in lv.tags if t != lv.primary and t != "keypoint" and t in W)
    parts = {
        "тип:" + lv.primary: W[lv.primary],
        "удари": W["hits"] * min(lv.hits_eff, P.hits_cap),
        "хибні пробої": W["fb"] * min(lv.fb, P.fb_cap),
        "хвіст": W["wick"] if lv.wick else 0.0,
        "інші ознаки": extra,
        "екстремум": W["extremum"] if lv.extremum else 0.0,
    }
    sub = sum(parts.values())
    rnd = (1.0 + P.round_bonus) if is_round(lv.price, P.round_step, eps) else 1.0
    lw = 1.0 if lv.layer == "D1" else P.h1_weight
    return {"parts": parts, "sub": sub, "round": rnd, "layer_w": lw, "sigma": sub * rnd * lw}
