"""H1 → D1 (перехресна перевірка D1 з EA, ТЗ §2.1/S0) і злиття неділі з понеділком (R13)."""
from __future__ import annotations

import pandas as pd

AGG = {"open": "first", "high": "max", "low": "min", "close": "last",
       "tick_volume": "sum", "spread": "max", "real_volume": "sum"}


def h1_to_d1(h1: pd.DataFrame) -> pd.DataFrame:
    d = h1.groupby(h1.index.floor("D")).agg(AGG)
    d.index.name = "datetime"
    return d


def merge_sunday_into_monday(d1: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    """Неділя (weekday==6) зливається з наступним понеділком: open неділі, high/low — екстремуми, close понеділка."""
    sundays = [ts for ts in d1.index if ts.weekday() == 6]
    if not sundays:
        return d1, []
    d = d1.copy()
    events: list[dict] = []
    for s in sundays:
        mon = s + pd.Timedelta(days=1)
        if mon in d.index:
            r = d.loc[mon].copy()
            sr = d.loc[s]
            r["open"], r["high"], r["low"] = sr["open"], max(sr["high"], r["high"]), min(sr["low"], r["low"])
            r["tick_volume"] += sr["tick_volume"]
            r["real_volume"] += sr["real_volume"]
            r["spread"] = max(sr["spread"], r["spread"])
            d.loc[mon] = r
            events.append({"sunday": str(s.date()), "merged_into": str(mon.date())})
        else:  # понеділка ще немає (кінець історії) — неділю лишаємо, поки не з'явиться понеділок
            events.append({"sunday": str(s.date()), "merged_into": None})
            continue
        d = d.drop(index=s)
    return d, events


def compare_d1(d1_ea: pd.DataFrame, d1_agg: pd.DataFrame, tol: float) -> tuple[float, pd.DataFrame]:
    """Порівняння OHLC за спільними днями. Перший день H1 пропускаємо (історія може починатися посеред доби)."""
    first_h1_day = d1_agg.index.min()
    common = d1_ea.index.intersection(d1_agg.index)
    common = common[common > first_h1_day]
    if len(common) == 0:
        return 0.0, pd.DataFrame()
    a, b = d1_ea.loc[common, ["open", "high", "low", "close"]], d1_agg.loc[common, ["open", "high", "low", "close"]]
    bad = ((a - b).abs() > tol).any(axis=1)
    diff = pd.concat([a[bad].add_prefix("ea_"), b[bad].add_prefix("h1_")], axis=1)
    return float(1 - bad.mean()), diff
