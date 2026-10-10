"""HistoryFeed/DataView: причинні зрізи «лише закриті бари ≤ t» (P3). Один об'єкт для replay і live."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from core.timeutil import TF_SECONDS, ns_array, ns_of

S = 10**9
NS_TF = {tf: TF_SECONDS[tf] * S for tf in TF_SECONDS}


@dataclass
class BarArrays:
    ns: np.ndarray
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    tf_ns: int


class HistoryFeed:
    def __init__(self, m15: pd.DataFrame, h1: pd.DataFrame, d1: pd.DataFrame):
        self.df = {"M15": m15, "H1": h1, "D1": d1}
        self.ns = {tf: ns_array(df.index) for tf, df in self.df.items()}
        self.spread = m15["spread"].to_numpy()
        self.close = m15["close"].to_numpy()
        self.open = m15["open"].to_numpy()
        self.high = m15["high"].to_numpy()
        self.low = m15["low"].to_numpy()

    def __len__(self):
        return len(self.df["M15"])

    def arrays(self, tf: str) -> "BarArrays":
        """numpy-масиви ТФ (кешуються на feed)."""
        cache = self.__dict__.setdefault("_arr", {})
        if tf not in cache:
            d = self.df[tf]
            cache[tf] = BarArrays(self.ns[tf], d["open"].to_numpy(float), d["high"].to_numpy(float),
                                  d["low"].to_numpy(float), d["close"].to_numpy(float), NS_TF[tf])
        return cache[tf]

    def pos(self, t) -> int:
        """Індекс M15-бару з часом відкриття t."""
        key = ns_of(t)
        i = int(np.searchsorted(self.ns["M15"], key))
        if i >= len(self) or self.ns["M15"][i] != key:
            raise KeyError(f"M15-бар {pd.Timestamp(t)} відсутній")
        return i

    def closed_count(self, tf: str, close_ns: int) -> int:
        """Скільки барів TF закрито на момент close_ns: open + tf ≤ close_ns."""
        return int(np.searchsorted(self.ns[tf], close_ns - NS_TF[tf], side="right"))

    def view(self, i: int) -> "DataView":
        tc = int(self.ns["M15"][i]) + NS_TF["M15"]
        return DataView(self, i, tc, self.closed_count("H1", tc), self.closed_count("D1", tc))


@dataclass
class DataView:
    feed: HistoryFeed
    i: int
    tc_ns: int            # момент закриття поточного M15-бару
    n_h1: int
    n_d1: int

    @property
    def t_open(self) -> pd.Timestamp:
        return pd.Timestamp(self.feed.df["M15"].index[self.i])

    @property
    def tc(self) -> pd.Timestamp:
        return pd.Timestamp(self.tc_ns, unit="ns")

    @property
    def m15(self) -> pd.DataFrame:
        return self.feed.df["M15"].iloc[: self.i + 1]

    @property
    def h1(self) -> pd.DataFrame:
        return self.feed.df["H1"].iloc[: self.n_h1]

    @property
    def d1(self) -> pd.DataFrame:
        return self.feed.df["D1"].iloc[: self.n_d1]

    def last_open(self, tf: str):
        n = {"M15": self.i + 1, "H1": self.n_h1, "D1": self.n_d1}[tf]
        return None if n == 0 else pd.Timestamp(self.feed.df[tf].index[n - 1])
