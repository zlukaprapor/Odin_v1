"""python -m tools.levels_cli EURUSD [--asof 2026.09.17T17:00] [--n 12] [--eps-atr 0.05] [--no-h1]
Показує рівні поруч із ціною на момент закриття M15-бару: тип, σ (і з чого складається), удари, відстань."""
from __future__ import annotations

import argparse
import sys

from core.config import load_config
from core.timeutil import parse_bar_time
from levels.book import LevelBook
from levels.params import LevelParams
from pipeline.replay import build_feed
from tools.common import resolve_config, resolve_path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("symbol")
    ap.add_argument("--asof", help="час відкриття M15-бару (за замовч. — останній)")
    ap.add_argument("--n", type=int, default=12, help="скільки рівнів показати з кожного боку ціни")
    ap.add_argument("--config", default="base")
    ap.add_argument("--data-dir")
    ap.add_argument("--eps-atr", type=float, help="перевизначити levels.eps_atr_frac")
    ap.add_argument("--no-h1", action="store_true", help="лише шар D1")
    a = ap.parse_args(argv)
    cfg = load_config(resolve_config(a.config))
    spec = cfg.symbols[a.symbol]
    feed, _, _ = build_feed(cfg, a.symbol, resolve_path(a.data_dir or cfg.get("paths.data_dir")), validate=False)
    i = feed.pos(parse_bar_time(a.asof)) if a.asof else len(feed) - 1
    v = feed.view(i)
    over = {"levels.eps_atr_frac": a.eps_atr} if a.eps_atr else None
    P = LevelParams.from_config(cfg, a.symbol, over, use_h1=not a.no_h1)
    book = LevelBook(P, a.symbol)
    book.advance(feed, v.n_d1, v.n_h1)
    price, atr = float(feed.close[i]), book.atr_now()
    print(f"{a.symbol} на закритті {v.t_open + (v.tc - v.t_open):%Y.%m.%d %H:%M}  ціна {price:.{spec.digits}f}  "
          f"ATR_D {atr / spec.pip_size:.0f} п  ε {P.eps(atr) / spec.pip_size:.2f} п  активних: "
          + ", ".join(f"{k} {len(e.levels)}" for k, e in book.eng.items()))
    allv = sorted((lv for lv in book.active()), key=lambda x: x.price)
    above = [x for x in allv if x.price >= price][: a.n][::-1]
    below = [x for x in allv if x.price < price][-a.n:][::-1]
    rk = {r["uid"]: r for r in book.ranked(price, top=10**6)}
    top5 = {r["uid"] for r in book.ranked(price)}
    hdr = f"{'':2}{'ціна':>10} {'шар':>3} {'тип':<12} {'σ':>6} {'удари':>6} {'стан':<9} {'до ціни, п':>10}  розклад σ"
    print(hdr)
    def row(lv):
        r = rk.get(lv.uid)
        sig = f"{r['sigma']:.1f}" if r else "—"
        parts = ", ".join(f"{k.replace('тип:', '')} {v:.1f}" for k, v in (r["parts"].items() if r else []) if v)
        mark = "★" if lv.uid in top5 else ("·" if r else " ")
        return f"{mark:2}{lv.price:>10.{spec.digits}f} {lv.layer:>3} {lv.primary:<12} {sig:>6} {lv.hits_eff:>6.1f} {lv.status:<9} {(lv.price - price) / spec.pip_size:>10.1f}  {parts}"
    for lv in above:
        print(row(lv))
    print(f"{'':2}{'--- ціна ---':^40}")
    for lv in below:
        print(row(lv))
    print("★ — у топ-5 сильних; · — торгівельний, але слабший; порожньо — не торгівельний (чекає підтвердження/пробитий)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
