"""Читання CSV від EA (ТЗ §2.1, §2.5). EA перезаписує файл неатомарно → debounce + повторні спроби (R5/R8)."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from core.timeutil import BAR_FMT

COLUMNS = ["datetime", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"]
NUM = ["open", "high", "low", "close"]


class DataError(Exception):
    pass


def csv_path(data_dir: str | Path, symbol: str, tf: str) -> Path:
    return Path(data_dir) / f"{symbol}_{tf}.csv"


def _parse(path: Path) -> pd.DataFrame:
    with open(path, "rb") as fh:                     # EA пише рядки з \r\n: відсутність кінцевого переводу = запис ще триває
        fh.seek(0, os.SEEK_END)
        if fh.tell() == 0:
            raise DataError(f"{path.name}: порожній файл")
        fh.seek(-1, os.SEEK_END)
        if fh.read(1) != b"\n":
            raise DataError(f"{path.name}: файл не закінчується переводом рядка (запис триває?)")
    df = pd.read_csv(path, dtype={"datetime": str})
    if list(df.columns) != COLUMNS:
        raise DataError(f"{path.name}: заголовок {list(df.columns)} ≠ {COLUMNS}")
    if df.empty:
        raise DataError(f"{path.name}: порожній файл")
    ts = pd.to_datetime(df["datetime"], format=BAR_FMT, errors="coerce")
    if ts.isna().any():
        raise DataError(f"{path.name}: нерозпізнаний datetime у рядку {int(ts.isna().idxmax()) + 2}")
    for c in NUM + ["tick_volume", "spread", "real_volume"]:
        df[c] = pd.to_numeric(df[c], errors="raise")
    if df[NUM + ["tick_volume", "spread", "real_volume"]].isna().any().any():
        raise DataError(f"{path.name}: NaN у цінах (обірваний рядок?)")
    df.index = pd.DatetimeIndex(ts, name="datetime")
    return df.drop(columns=["datetime"])


def read_csv(path: str | Path, retries: int = 5, debounce_ms: int = 700) -> pd.DataFrame:
    """Debounce: якщо файл змінено менш ніж debounce_ms тому — зачекати; при помилці парсингу — повтор."""
    path = Path(path)
    if not path.exists():
        raise DataError(f"{path}: файл не знайдено")
    last: Exception | None = None
    for attempt in range(max(1, retries)):
        age_ms = (time.time() - os.stat(path).st_mtime) * 1000
        if debounce_ms and age_ms < debounce_ms:
            time.sleep((debounce_ms - age_ms) / 1000)
        try:
            return _parse(path)
        except (DataError, ValueError, pd.errors.ParserError) as e:  # напівзаписаний файл
            last = e
            time.sleep(min(0.2 * (attempt + 1), 1.0) if debounce_ms else 0)
    raise DataError(f"{path.name}: не вдалося прочитати після {retries} спроб: {last}")


@dataclass
class SymbolData:
    symbol: str
    m15: pd.DataFrame
    h1: pd.DataFrame
    d1: pd.DataFrame


def load_symbol(data_dir, symbol: str, retries: int = 5, debounce_ms: int = 700) -> SymbolData:
    return SymbolData(symbol,
                      read_csv(csv_path(data_dir, symbol, "M15"), retries, debounce_ms),
                      read_csv(csv_path(data_dir, symbol, "H1"), retries, debounce_ms),
                      read_csv(csv_path(data_dir, symbol, "D1"), retries, debounce_ms))
