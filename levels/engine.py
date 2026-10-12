"""LayerEngine — рівні одного шару (D1 або H1), будуються ЗЛІВА НАПРАВО лише з закритих барів (P3, ТЗ §3.2).

Порядок обробки бару i (детермінований):
  A. взаємодія наявних рівнів із баром (удар / недобій / хибний пробій / пробій / фліп дзеркала)
  B. ключова точка: фрактал k барів → стає відомою на закритті бару j+k  (причинність)
  C. паранормальний бар і гепи → рівні (потребують підтверджень)
  D. «trend_break»: екстремум, з якого оновлено протилежний свінг
  E. архівація (вік, TTL пробитих, ліміт кількості)
"""
from __future__ import annotations

import bisect
import math

import numpy as np

from core.timeutil import BAR_FMT
from levels.strength import PRIORITY, WEAK

import pandas as pd

NS_DAY = 86400 * 10**9


def fmt_ns(ns: int) -> str:
    return pd.Timestamp(int(ns), unit="ns").strftime(BAR_FMT)


class Level:
    __slots__ = ("uid", "layer", "kind", "price", "seq", "origin_i", "origin_ns", "created_i", "created_ns", "side",
                 "status", "hits", "near", "fb", "pierce", "flips", "last_touch_i", "last_near_i", "cur_cons",
                 "max_cons", "last_activity_ns", "broken_ns", "has_fractal", "para", "gap", "tb", "hist", "wick",
                 "extremum", "tags", "primary", "ended_ns", "version", "memo", "ev_count")

    def __init__(self, uid, layer, kind, price, seq, origin_i, origin_ns, created_i, created_ns, side):
        self.uid, self.layer, self.kind, self.price, self.seq = uid, layer, kind, price, seq
        self.origin_i, self.origin_ns, self.created_i, self.created_ns, self.side = origin_i, origin_ns, created_i, created_ns, side
        self.status = "active"
        self.hits = 1
        self.near = self.fb = self.pierce = self.flips = 0
        self.last_touch_i = self.last_near_i = -10
        self.cur_cons = self.max_cons = 1
        self.last_activity_ns = created_ns
        self.broken_ns = None
        self.has_fractal = self.para = self.gap = self.tb = self.hist = self.wick = self.extremum = False
        self.tags: tuple = ()
        self.primary = "keypoint"
        self.ended_ns = None
        self.version = 0
        self.memo = None
        self.ev_count = {}

    @property
    def hits_eff(self) -> float:
        return self.hits + 0.5 * self.near

    def needs_confirm(self, P) -> bool:
        return (not self.has_fractal) and self.hits_eff < P.confirm_hits

    def tradable(self, P) -> bool:
        return (self.status == "active" and not self.needs_confirm(P)
                and self.hits_eff >= P.min_tradable.get(self.layer, 1))

    def snapshot(self) -> tuple:
        return (self.layer, self.uid, round(self.price, 8), self.status, self.hits, self.near, self.fb, self.pierce,
                self.flips, self.max_cons, self.tags, self.wick, self.extremum, self.side)


class LayerEngine:
    def __init__(self, layer: str, P, symbol: str):
        self.layer, self.P, self.symbol = layer, P, symbol
        self.k = int(P.fractal_k[layer])
        self.prices: list[tuple[float, int]] = []
        self.levels: dict[int, Level] = {}
        self.all: dict[str, Level] = {}
        self.seq = 0
        self.n = 0
        self.events: list[tuple] = []
        self.dirty: dict[str, Level] = {}
        self.sw_h = self.sw_l = None            # (Level, j, price, prev_price): prev_price — попередній свінг того ж боку
        self.last_day = -1
        self.last_ns = None
        self.last_close = None
        self.last_eps = None
        self.version = 0

    # ---------------- службові ----------------
    NOISY = {"break": 6, "flip": 6, "fb": 10, "pierce": 6, "floating": 4, "reactivate": 4, "touch": 20, "near_miss": 10}

    def _ev(self, lv: Level, ns: int, name: str, **details):
        if name in ("touch", "near_miss") and not self.P.log_touch.get(self.layer, False):
            return
        cap = self.NOISY.get(name)
        if cap is not None:                      # шумні однотипні події одного рівня — лише перші N у журналі
            cnt = lv.ev_count.get(name, 0)
            lv.ev_count[name] = cnt + 1
            if cnt >= cap:
                return
        self.events.append((lv.uid, self.layer, fmt_ns(ns), name, details))

    def _touch_dirty(self, lv: Level):
        lv.version += 1
        lv.memo = None
        self.dirty[lv.uid] = lv
        self.version += 1

    def _retag(self, lv: Level, ns: int):
        tags = []
        if lv.tb: tags.append("trend_break")
        if lv.flips > 0: tags.append("mirror")
        if lv.hist: tags.append("historical")
        if lv.fb > 0: tags.append("fb_formed")
        if lv.hits_eff >= self.P.min_hits and lv.pierce == 0: tags.append("limit")
        if lv.max_cons >= self.P.cons_min_bars: tags.append("consolidation")
        if lv.para: tags.append("paranormal")
        if lv.gap: tags.append("gap")
        if lv.has_fractal or not tags: tags.append("keypoint")
        new = tuple(tags)
        if new != lv.tags:
            old = lv.primary if lv.tags else None
            lv.tags, lv.primary = new, new[0]
            if old is not None and old != lv.primary:
                self._ev(lv, ns, "retype", frm=old, to=lv.primary)

    def _find_near(self, price: float, eps: float):
        a = bisect.bisect_left(self.prices, (price - eps, -1))
        b = bisect.bisect_right(self.prices, (price + eps, 1 << 60))
        best, bd = None, None
        for _, seq in self.prices[a:b]:
            d = abs(self.levels[seq].price - price)
            if bd is None or d < bd or (d == bd and seq < best.seq):
                best, bd = self.levels[seq], d
        return best

    def _new_level(self, kind, price, origin_i, origin_ns, i, ns, side) -> Level:
        self.seq += 1
        uid = f"{self.symbol}|{self.layer}|{fmt_ns(origin_ns)}|{kind}"
        lv = Level(uid, self.layer, kind, price, self.seq, origin_i, origin_ns, i, ns, side)
        self.levels[lv.seq] = lv
        self.all[uid] = lv
        bisect.insort(self.prices, (price, lv.seq))
        return lv

    def _away(self, lv: Level, arr, i: int, since: int) -> bool:
        """Чи відходила ціна від рівня на ≥ retouch_atr_frac·ATR_D між барами since і i? (інакше це той самий «візит»)"""
        if since < 0 or i - since > 200:
            return True
        lo = since + 1
        if lo >= i:
            return False
        atr = self.cur_atr
        R = self.P.retouch_atr_frac * atr if atr is not None and atr == atr else 10 * self.P.pip
        if lv.side < 0:
            return bool(np.any(arr.h[lo:i] <= lv.price - R))
        return bool(np.any(arr.l[lo:i] >= lv.price + R))

    # ---------------- A. взаємодія ----------------
    def _interact(self, lv: Level, i, ns, o, h, l, c, eps, nm, arr):
        L, s = lv.price, lv.side
        if s < 0:
            zone, pierce = h >= L - eps, h > L + eps
            near = (not zone) and h >= L - nm
            beyond, back = c > L + eps, c <= L
        else:
            zone, pierce = l <= L + eps, l < L - eps
            near = (not zone) and l <= L + nm
            beyond, back = c < L - eps, c >= L
        if not zone:
            lv.cur_cons = 0
            if near:
                if lv.last_near_i != i - 1 and self._away(lv, arr, i, max(lv.last_touch_i, lv.last_near_i)):
                    lv.near += 1
                    lv.last_activity_ns = ns
                    self._ev(lv, ns, "near_miss")
                    self._retag(lv, ns)
                    self._touch_dirty(lv)
                lv.last_near_i = i
            return
        lv.last_activity_ns = ns
        if pierce and beyond:                                   # ПРОБІЙ: закриття за L±ε
            lv.status = "broken"
            lv.side = -lv.side
            lv.broken_ns = ns
            lv.pierce += 1
            lv.cur_cons = 0
            self._ev(lv, ns, "break", close=c)
            self._retag(lv, ns)
            self._touch_dirty(lv)
            return
        consecutive = lv.last_touch_i == i - 1                  # поспіль = той самий «візит» (проторговка)
        new_visit = False
        if consecutive:
            lv.cur_cons += 1
        else:
            new_visit = self._away(lv, arr, i, lv.last_touch_i)  # новий удар лише після помітного відходу від рівня
            if new_visit:
                lv.hits += 1
            lv.cur_cons = 1
        lv.max_cons = max(lv.max_cons, lv.cur_cons)
        lv.last_touch_i = i
        if ns - lv.origin_ns >= self.P.historical_days * NS_DAY:
            lv.hist = True
        ambiguous = False
        if pierce:
            lv.pierce += 1
            if back:                                            # ХИБНИЙ ПРОБІЙ: виколов за ε і закрився назад
                if new_visit or consecutive is False and lv.hits == 1:
                    lv.fb += 1
                self._ev(lv, ns, "fb", depth=(h - L) if s < 0 else (L - l))
            else:                                               # виколов, закрився у смузі між L і L±ε
                ambiguous = True
                self._ev(lv, ns, "pierce", extreme=h if s < 0 else l)
        else:
            self._ev(lv, ns, "touch")
        if lv.status == "broken":                               # утримався з нового боку → дзеркальний
            lv.status = "active"
            lv.flips += 1
            self._ev(lv, ns, "flip")
        elif lv.status == "floating" and lv.cur_cons >= self.P.cons_min_bars:
            lv.status = "active"
            self._ev(lv, ns, "reactivate")
        self._retag(lv, ns)
        if ambiguous and lv.status == "active" and lv.primary in WEAK:
            lv.status = "floating"
            self._ev(lv, ns, "floating")
        self._touch_dirty(lv)

    # ---------------- B/C. нові рівні ----------------
    def _retro_hits(self, lv: Level, j: int, i: int, arr, eps: float):
        """Бари j+1..i, що підтверджують фрактал, — це той самий візит до рівня: лише проторговка, без нових ударів."""
        lv.last_touch_i = j
        for t in range(j + 1, i + 1):
            ext = arr.h[t] if lv.side < 0 else arr.l[t]
            gap = (lv.price - ext) if lv.side < 0 else (ext - lv.price)
            if gap <= eps and lv.last_touch_i == t - 1:
                lv.cur_cons += 1
                lv.max_cons = max(lv.max_cons, lv.cur_cons)
                lv.last_touch_i = t
            else:
                break

    def _keypoint(self, kind: str, j: int, i: int, arr, eps: float):
        price = arr.h[j] if kind == "H" else arr.l[j]
        rng = arr.h[j] - arr.l[j]
        if kind == "H":
            wick_len = arr.h[j] - max(arr.o[j], arr.c[j])
        else:
            wick_len = min(arr.o[j], arr.c[j]) - arr.l[j]
        wick = rng > 0 and wick_len / rng >= self.P.wick_min_frac
        lo_ns = arr.ns[j] - self.P.extremum_days * NS_DAY
        a = int(np.searchsorted(arr.ns, lo_ns, side="left"))
        extremum = j - a >= 3 and (price >= arr.h[a:j].max() if kind == "H" else price <= arr.l[a:j].min())
        ns_i = int(arr.ns[i])
        lv = self._find_near(price, eps)
        if lv is not None:
            lv.has_fractal = True
            lv.wick |= bool(wick)
            lv.extremum |= bool(extremum)
            self._retag(lv, ns_i)
            self._touch_dirty(lv)
        else:
            lv = self._new_level(kind, float(price), j, int(arr.ns[j]), i, ns_i, -1 if kind == "H" else 1)
            lv.has_fractal, lv.wick, lv.extremum = True, bool(wick), bool(extremum)
            self._retro_hits(lv, j, i, arr, eps)
            self._retag(lv, ns_i)
            self._ev(lv, ns_i, "create", price=float(price), origin=fmt_ns(arr.ns[j]), kind=kind)
            self._touch_dirty(lv)
        if kind == "H":
            self.sw_h = (lv, j, float(price), self.sw_h[2] if self.sw_h else None)
        else:
            self.sw_l = (lv, j, float(price), self.sw_l[2] if self.sw_l else None)

    def _special(self, tag: str, kind: str, price: float, i: int, arr, eps: float):
        ns = int(arr.ns[i])
        lv = self._find_near(price, eps)
        if lv is not None:
            if tag == "para":
                lv.para = True
            else:
                lv.gap = True
            self._retag(lv, ns)
            self._touch_dirty(lv)
            return
        side = 1 if arr.c[i] > price else -1
        lv = self._new_level(kind, float(price), i, ns, i, ns, side)
        if tag == "para":
            lv.para = True
        else:
            lv.gap = True
        self._retag(lv, ns)
        self._ev(lv, ns, "create", price=float(price), origin=fmt_ns(ns), kind=kind)
        self._touch_dirty(lv)

    # ---------------- E. архівація ----------------
    def _archive(self, lv: Level, ns: int, reason: str):
        lv.status = "archived"
        lv.ended_ns = ns
        self.levels.pop(lv.seq, None)
        idx = bisect.bisect_left(self.prices, (lv.price, lv.seq))
        if idx < len(self.prices) and self.prices[idx] == (lv.price, lv.seq):
            self.prices.pop(idx)
        self._ev(lv, ns, "archive", reason=reason)
        self._touch_dirty(lv)

    def _age_out(self, ns: int):
        P = self.P
        for lv in sorted(self.levels.values(), key=lambda x: x.seq):
            if lv.status == "broken" and ns - lv.broken_ns > P.broken_ttl_days * NS_DAY:
                self._archive(lv, ns, "broken_ttl")
            elif ns - lv.last_activity_ns > P.max_age_days * NS_DAY:
                self._archive(lv, ns, "age")
        excess = len(self.levels) - P.max_levels
        if excess > 0:
            weakest = sorted(self.levels.values(),
                             key=lambda x: (-PRIORITY.index(x.primary), x.hits_eff, x.last_activity_ns, x.seq))
            for lv in weakest[:excess]:
                self._archive(lv, ns, "limit")

    # ---------------- головний крок ----------------
    def process(self, i: int, arr, eps: float, atr_d: float | None):
        P = self.P
        ns = int(arr.ns[i])
        o, h, l, c = float(arr.o[i]), float(arr.h[i]), float(arr.l[i]), float(arr.c[i])
        self.last_eps = eps
        self.cur_atr = atr_d
        # A
        if self.prices:
            nm = P.near_miss_mult * eps
            a = bisect.bisect_left(self.prices, (l - nm, -1))
            b = bisect.bisect_right(self.prices, (h + nm, 1 << 60))
            for _, seq in list(self.prices[a:b]):
                self._interact(self.levels[seq], i, ns, o, h, l, c, eps, nm, arr)
        # B
        k, j = self.k, i - self.k
        if j >= k:
            left_h, right_h = arr.h[j - k:j], arr.h[j + 1:j + k + 1]
            if arr.h[j] > left_h.max() and arr.h[j] >= right_h.max():
                self._keypoint("H", j, i, arr, eps)
            left_l, right_l = arr.l[j - k:j], arr.l[j + 1:j + k + 1]
            if arr.l[j] < left_l.min() and arr.l[j] <= right_l.min():
                self._keypoint("L", j, i, arr, eps)
        # C
        n = P.atr_n
        if i >= n:
            avg = float((arr.h[i - n:i] - arr.l[i - n:i]).mean())
            if avg > 0 and (h - l) >= P.para_hi * avg:
                self._special("para", "P", h, i, arr, eps)
                self._special("para", "Q", l, i, arr, eps)
        if i >= 1:
            gap = abs(o - float(arr.c[i - 1]))
            thr = P.gap_min_atr_frac * atr_d if atr_d is not None and atr_d == atr_d else 10 * P.pip
            if gap > 0 and gap >= thr:
                self._special("gap", "G", float(arr.c[i - 1]), i, arr, eps)
                self._special("gap", "O", o, i, arr, eps)
        # D
        # вершина висхідного тренду (HH) → зламано останній свінг-лоу; дно низхідного (LL) → зламано останній свінг-хай
        if (self.sw_l and self.sw_h and l < self.sw_l[2] and self.sw_h[1] > self.sw_l[1] and not self.sw_h[0].tb
                and self.sw_h[3] is not None and self.sw_h[2] > self.sw_h[3]):
            lv = self.sw_h[0]; lv.tb = True
            self._retag(lv, ns); self._ev(lv, ns, "trend_break", broke=self.sw_l[2]); self._touch_dirty(lv)
        if (self.sw_h and self.sw_l and h > self.sw_h[2] and self.sw_l[1] > self.sw_h[1] and not self.sw_l[0].tb
                and self.sw_l[3] is not None and self.sw_l[2] < self.sw_l[3]):
            lv = self.sw_l[0]; lv.tb = True
            self._retag(lv, ns); self._ev(lv, ns, "trend_break", broke=self.sw_h[2]); self._touch_dirty(lv)
        # E
        day = ns // NS_DAY
        if day != self.last_day:
            self.last_day = day
            self._age_out(ns)
        self.n = i + 1
        self.last_ns, self.last_close = ns, c

    def drain(self):
        ev, dirty = self.events, list(self.dirty.values())
        self.events, self.dirty = [], {}
        return ev, dirty
