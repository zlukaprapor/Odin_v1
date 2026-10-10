"""Перевірки коректності рівнів: «батч ↔ інкремент» і «події не з майбутнього» (ТЗ §7.0, S1)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from data.feed import HistoryFeed, NS_TF
from levels.book import LevelBook

NS_DAY, NS_HOUR = NS_TF["D1"], NS_TF["H1"]


def sliced_feed(feed: HistoryFeed, years: float = 3.0) -> HistoryFeed:
    """Хвіст історії (щоб перевірка була швидкою). Обидві гілки порівняння стартують з одного й того ж місця."""
    cut = feed.df["H1"].index[-1] - pd.Timedelta(days=365 * years)
    return HistoryFeed(feed.df["M15"].iloc[-10:], feed.df["H1"][feed.df["H1"].index >= cut],
                       feed.df["D1"][feed.df["D1"].index >= cut - pd.Timedelta(days=20)])


def batch_vs_incremental(feed: HistoryFeed, P, steps: int = 200, samples: int = 8) -> tuple[bool, str]:
    H, D = feed.arrays("H1"), feed.arrays("D1")
    nH = len(H.ns)
    if nH < steps + 100:
        return False, f"замало H1-барів ({nH}) для перевірки"
    nd = lambda h: int(np.searchsorted(D.ns + NS_DAY, H.ns[h] + NS_HOUR, side="right"))
    start = nH - steps
    inc = LevelBook(P, P.symbol)
    inc.advance(feed, nd(start - 1), start)
    snaps = {}
    for h in range(start, nH):
        inc.advance(feed, nd(h), h + 1)
        snaps[h] = inc.snapshot()
    pts = sorted({int(x) for x in np.linspace(start, nH - 1, samples)})
    bad = []
    for h in pts:
        b = LevelBook(P, P.symbol)
        b.advance(feed, nd(h), h + 1)
        if b.snapshot() != snaps[h]:
            a, c = set(b.snapshot()), set(snaps[h])
            bad.append(f"H1#{h}: різниця {len(a ^ c)} рядків")
    n_lv = len(snaps[nH - 1])
    return (not bad), (f"{steps} кроків, {len(pts)} контрольних точок, рівнів у стані: {n_lv} — " + ("збігається" if not bad else "; ".join(bad)))


def future_events(store, symbol: str, feed: HistoryFeed, variant: str = "base") -> list[str]:
    """Події рівнів із bar_time пізнішим за останній бар даних відповідного шару."""
    last = {"D1": pd.Timestamp(feed.df["D1"].index[-1]), "H1": pd.Timestamp(feed.df["H1"].index[-1])}
    out = []
    for layer, lim in last.items():
        rows = store.query("SELECT COUNT(*) c, MAX(bar_time) m FROM level_events WHERE symbol=? AND layer=? AND variant=?"
                           " AND bar_time>?", (symbol, layer, variant, lim.strftime("%Y.%m.%dT%H:%M")))
        if rows[0]["c"]:
            out.append(f"{symbol} {layer}: {rows[0]['c']} подій після останнього бару даних ({rows[0]['m']} > {lim:%Y.%m.%dT%H:%M})")
    return out
