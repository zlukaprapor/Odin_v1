"""Модуль S1 «LEVELS»: рівні D1+H1 на момент закриття M15-бару t; найближчі сильні рівні; зона близькості."""
from __future__ import annotations

from context.stops import stop_distance
from core.reasons import describe
from levels.book import LevelCache
from levels.params import LevelParams


def _brief(r: dict, price: float, spec, delta: float) -> dict:
    d = r["price"] - price
    return {"uid": r["uid"], "layer": r["layer"], "price": round(r["price"], spec.digits), "type": r["type"],
            "sigma": round(r["sigma"], 2), "hits": r["hits"], "cross": r["cross"],
            "dist_pips": round(d / spec.pip_size, 1), "dist_stops": round(abs(d) / delta, 2) if delta else None}


def s1_levels(ctx):
    from pipeline.pipeline import ModuleResult
    cfg, spec, view = ctx.cfg, ctx.spec, ctx.view
    P = ctx.state.setdefault("_params", {}).get(ctx.symbol)
    if P is None:
        P = ctx.state["_params"][ctx.symbol] = LevelParams.from_config(cfg, ctx.symbol)
    cache = ctx.state.setdefault("_levels", LevelCache())
    book, up = cache.get(ctx.symbol, P, view.feed, view.n_d1, view.n_h1)
    price = float(view.feed.close[view.i])
    atr = book.atr_now()
    delta = stop_distance(cfg, spec, price, atr)
    prox = cfg.get("proximity_stops", 6)
    ranked = book.ranked(price)
    up_l, dn_l = book.nearest(price)
    brief = [_brief(r, price, spec, delta) for r in ranked]
    near = [b for b in brief if b["dist_stops"] is not None and b["dist_stops"] <= prox]
    inputs = {"price": round(price, spec.digits), "atr_d": None if atr is None or atr != atr else round(atr / spec.pip_size, 1),
              "eps_pips": round(P.eps(atr) / spec.pip_size, 2), "stop_pips": round(delta / spec.pip_size, 1),
              "active": {k: len(e.levels) for k, e in book.eng.items()}, "ranked": brief,
              "nearest_up": up_l and {**up_l, "dist_pips": round((up_l["price"] - price) / spec.pip_size, 1)},
              "nearest_down": dn_l and {**dn_l, "dist_pips": round((dn_l["price"] - price) / spec.pip_size, 1)}}
    best = min((b["dist_stops"] for b in brief if b["dist_stops"] is not None), default=None)
    checks = [{"name": "strong_level_near", "value": best, "threshold": f"≤ {prox} стопів до одного з ≤ {P.max_strong} сильних рівнів",
               "passed": bool(near)}]
    rows, events = (up.rows, up.events) if ctx.persist else ([], [])
    if near:
        return ModuleResult("S1", "LEVELS", "ok", None, "", inputs, checks, {"near_level": 1}, rows, events)
    return ModuleResult("S1", "LEVELS", "rejected", "LEVEL_NONE_NEAR", describe("LEVEL_NONE_NEAR"), inputs, checks,
                        {}, rows, events)
