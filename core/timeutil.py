"""Час (ТЗ §2.1): весь час — серверний час брокера, без конвертації; naive datetime. bar_time = час ВІДКРИТТЯ бару."""
from __future__ import annotations

import calendar
from datetime import datetime

import pandas as pd

BAR_FMT = "%Y.%m.%dT%H:%M"
TF_SECONDS = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400}


def tf_delta(tf: str) -> pd.Timedelta:
    return pd.Timedelta(seconds=TF_SECONDS[tf])


def parse_bar_time(s: str) -> pd.Timestamp:
    return pd.Timestamp(datetime.strptime(s.strip(), BAR_FMT))


def format_bar_time(ts) -> str:
    return pd.Timestamp(ts).strftime(BAR_FMT)


def bar_close(open_ts, tf: str) -> pd.Timestamp:
    return pd.Timestamp(open_ts) + tf_delta(tf)


def floor_tf(ts, tf: str) -> pd.Timestamp:
    ts = pd.Timestamp(ts)
    if tf == "D1":
        return ts.floor("D")
    return ts.floor(f"{TF_SECONDS[tf]}s")


def naive_to_epoch(ts) -> float:
    """Naive-час, трактований як UTC → epoch (для порівняння з mtime файлу; див. data/freshness.py)."""
    return float(calendar.timegm(pd.Timestamp(ts).timetuple()))


def ns_array(index) -> "np.ndarray":
    """int64 наносекунди незалежно від резолюції pandas (у pandas 3 вона може бути s/us/ns)."""
    import numpy as np
    return pd.DatetimeIndex(index).values.astype("datetime64[ns]").astype("int64")


def ns_of(ts) -> int:
    return int(pd.Timestamp(ts).as_unit("ns").value)
