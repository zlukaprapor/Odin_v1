"""LevelBook — рівні символу: шар D1 + шар H1, ранжування, зони близькості. levels_asof(t) = стан після обробки барів ≤ t."""
from __future__ import annotations

import bisect
from dataclasses import dataclass

import numpy as np

from context.atr import atr_from_ranges
from data.feed import HistoryFeed
from levels.engine import LayerEngine, fmt_ns
from levels.strength import sigma_parts

NS_DAY = 86400 * 10**9
NS_HOUR = 3600 * 10**9


@dataclass
class Updates:
    rows: list          # знімки змінених рівнів (для таблиці levels)
    events: list        # level_events: (uid, layer, bar_time, event, details)


class LevelBook:
    def __init__(self, P, symbol: str):
        self.P, self.symbol = P, symbol
        self.eng = {"D1": LayerEngine("D1", P, symbol)}
        if P.use_h1:
            self.eng["H1"] = LayerEngine("H1", P, symbol)
        self.atr: list[float] = []          # ATR_D на закритті кожного обробленого D1-бару
        self.version = 0

    # ---------- узгодженість з потоком даних (live: файли переписуються) ----------
    def compatible(self, feed: HistoryFeed) -> bool:
        for layer, eng in self.eng.items():
            if eng.n:
                a = feed.arrays(layer)
                if len(a.ns) < eng.n or a.ns[eng.n - 1] != eng.last_ns or float(a.c[eng.n - 1]) != eng.last_close:
                    return False
        return True

    # ---------- просування ----------
    def advance(self, feed: HistoryFeed, n_d1: int, n_h1: int) -> Updates:
        P = self.P
        D = feed.arrays("D1")
        ed = self.eng["D1"]
        for i in range(ed.n, n_d1):
            lo = max(0, i - P.atr_lookback + 1)
            ranges = (D.h[lo:i + 1] - D.l[lo:i + 1])[::-1].tolist()
            a = atr_from_ranges(ranges, P.atr_n, P.atr_lookback, P.para_hi, P.para_lo)
            self.atr.append(a)
            ed.process(i, D, P.eps(a), a)
        if P.use_h1:
            H = feed.arrays("H1")
            eh = self.eng["H1"]
            if n_h1 > eh.n:
                cnt = np.searchsorted(D.ns[:len(self.atr)] + NS_DAY, H.ns[eh.n:n_h1] + NS_HOUR, side="right")
                for off, i in enumerate(range(eh.n, n_h1)):
                    c = int(cnt[off])
                    a = self.atr[c - 1] if c > 0 else None
                    eh.process(i, H, P.eps(a), a)
        rows, events = [], []
        for layer, eng in self.eng.items():
            ev, dirty = eng.drain()
            events += ev
            for lv in dirty:
                parts = sigma_parts(lv, P, eng.last_eps or 0.0)
                rows.append({"uid": lv.uid, "layer": layer, "price": lv.price, "type": lv.primary, "sigma": parts["sigma"],
                             "hits": lv.hits_eff, "created_bar": fmt_ns(lv.created_ns), "origin_bar": fmt_ns(lv.origin_ns),
                             "ended_bar": fmt_ns(lv.ended_ns) if lv.ended_ns else None, "status": lv.status, "kind": lv.kind,
                             "tags": list(lv.tags),
                             "features": {"hits": lv.hits, "near": lv.near, "fb": lv.fb, "pierce": lv.pierce, "flips": lv.flips,
                                          "max_cons": lv.max_cons, "wick": lv.wick, "extremum": lv.extremum,
                                          "has_fractal": lv.has_fractal, "side": lv.side, "sigma_parts": parts["parts"],
                                          "round": parts["round"], "layer_w": parts["layer_w"]}})
        self.version = sum(e.version for e in self.eng.values())
        return Updates(rows, events)

    # ---------- запити ----------
    def atr_now(self) -> float | None:
        return self.atr[-1] if self.atr else None

    def _cross(self, lv, eps: float) -> bool:
        other = self.eng.get("D1" if lv.layer == "H1" else "H1")
        if other is None:
            return False
        a = bisect.bisect_left(other.prices, (lv.price - eps, -1))
        b = bisect.bisect_right(other.prices, (lv.price + eps, 1 << 60))
        return any(other.levels[s].tradable(self.P) for _, s in other.prices[a:b])

    def ranked(self, price: float, top: int | None = None) -> list[dict]:
        """Сильні рівні поруч із ціною (гл.9): ≤ max_strong найсильніших у вікні ±rank_window_atr·ATR_D.
        Чиста функція від (стану книги, ціни): мемоізація лише для швидкості."""
        P = self.P
        atr = self.atr_now()
        eps = P.eps(atr)
        W = P.rank_window_atr * atr if atr is not None and atr == atr else 100 * P.pip
        out = []
        for layer, eng in self.eng.items():
            a = bisect.bisect_left(eng.prices, (price - W, -1))
            b = bisect.bisect_right(eng.prices, (price + W, 1 << 60))
            for _, seq in eng.prices[a:b]:
                lv = eng.levels[seq]
                if not lv.tradable(P):
                    continue
                m = lv.memo
                if m is None or m[0] != eps:
                    m = lv.memo = [eps, sigma_parts(lv, P, eps), -1, False]
                if m[2] != self.version:                      # міжшаровий збіг залежить від стану обох шарів
                    m[2], m[3] = self.version, self._cross(lv, eps)
                parts, cross = m[1], m[3]
                if cross and layer == "H1":
                    continue                                   # H1 збігся з D1: сила врахована ×cross_layer у D1
                sig = parts["sigma"] * (P.weights["cross_layer"] if cross else 1.0)
                if sig < P.min_sigma:
                    continue
                out.append({"uid": lv.uid, "layer": layer, "price": lv.price, "type": lv.primary, "tags": lv.tags,
                            "hits": lv.hits_eff, "sigma": sig, "cross": cross, "dist": lv.price - price,
                            "parts": parts["parts"], "side": lv.side})
        out.sort(key=lambda r: (-r["sigma"], abs(r["dist"]), r["uid"]))
        return out[: (top or P.max_strong)]

    def nearest(self, price: float) -> tuple[dict | None, dict | None]:
        """Найближчі торгівельні рівні вище/нижче ціни (без обмеження за σ-рангом)."""
        up = dn = None
        for eng in self.eng.values():
            idx = bisect.bisect_left(eng.prices, (price, -1))
            for _, seq in eng.prices[idx:idx + 25]:
                lv = eng.levels[seq]
                if lv.tradable(self.P) and (up is None or lv.price < up["price"]):
                    up = {"uid": lv.uid, "price": lv.price, "layer": lv.layer, "type": lv.primary}
                    break
            for _, seq in reversed(eng.prices[max(0, idx - 25):idx]):
                lv = eng.levels[seq]
                if lv.tradable(self.P) and (dn is None or lv.price > dn["price"]):
                    dn = {"uid": lv.uid, "price": lv.price, "layer": lv.layer, "type": lv.primary}
                    break
        return up, dn

    def active(self) -> list:
        return [lv for e in self.eng.values() for lv in e.levels.values()]

    def snapshot(self) -> list:
        """Детермінований знімок усього стану (для тестів «батч ↔ інкремент»)."""
        return sorted(lv.snapshot() for e in self.eng.values() for lv in e.all.values())


class LevelCache:
    """Тримає LevelBook на символ між барами; перебудовує, якщо дані «переписано» (live)."""

    def __init__(self):
        self.books: dict[str, tuple[str, LevelBook]] = {}

    def get(self, symbol: str, P, feed: HistoryFeed, n_d1: int, n_h1: int) -> tuple[LevelBook, Updates]:
        key = P.key()
        cur = self.books.get(symbol)
        book = cur[1] if cur and cur[0] == key else None
        if book is not None and (not book.compatible(feed) or book.eng["D1"].n > n_d1 or
                                 ("H1" in book.eng and book.eng["H1"].n > n_h1)):
            book = None                                       # пішли назад у часі (explain) або дані змінились
        if book is None:
            book = LevelBook(P, symbol)
        up = book.advance(feed, n_d1, n_h1)
        self.books[symbol] = (key, book)
        return book, up
