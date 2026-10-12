"""Fail-fast валідація даних (ТЗ §2.1). Повертає звіт із кодами; errors → зупинка з поясненням."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from core.timeutil import TF_SECONDS, ns_array
from core.units import SymbolSpec
from data.loader import COLUMNS, NUM, csv_path
from data.resample import compare_d1, h1_to_d1


SESSION_BREAK_SEC = 3 * 3600      # щоденна торгова перерва (напр. золото ~2 год) — не розрив даних


@dataclass
class Issue:
    level: str          # error | warn | info
    code: str
    message: str
    count: int = 1
    examples: list = field(default_factory=list)


@dataclass
class ValidationReport:
    symbol: str
    tf: str
    issues: list[Issue] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    def add(self, level, code, message, count=1, examples=None):
        self.issues.append(Issue(level, code, message, count, [str(x) for x in (list(examples) if examples is not None else [])[:5]]))

    @property
    def errors(self):
        return [i for i in self.issues if i.level == "error"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def raise_if_errors(self):
        if self.errors:
            raise DataValidationError(self)


class DataValidationError(Exception):
    def __init__(self, report: ValidationReport):
        self.report = report
        lines = [f"{report.symbol} {report.tf}: дані не пройшли валідацію:"]
        for i in report.errors:
            lines.append(f"  [{i.code}] {i.message} (шт.: {i.count}; приклади: {', '.join(i.examples)})")
        super().__init__("\n".join(lines))


def validate_price_precision(path: Path, digits: int) -> tuple[int, list]:
    """Скільки рядків мають більше `digits` знаків після крапки (читаємо СИРІ рядки, не float)."""
    raw = pd.read_csv(path, dtype=str)
    bad = pd.Series(False, index=raw.index)
    for c in NUM:
        frac = raw[c].str.split(".", n=1).str[1].fillna("")
        bad |= frac.str.len() > digits
    return int(bad.sum()), list(raw.loc[bad, "datetime"].head(5))


def validate_frame(df: pd.DataFrame, tf: str, spec: SymbolSpec, symbol: str,
                   raw_path: Path | None = None, max_gap_bars: int = 4) -> ValidationReport:
    rep = ValidationReport(symbol, tf)
    rep.stats["bars"] = len(df)
    # 1. OHLC
    o, h, l, c = (df[x].to_numpy() for x in NUM)
    bad = (h < np.maximum(o, c)) | (l > np.minimum(o, c)) | (h < l) | (o <= 0) | (h <= 0) | (l <= 0) | (c <= 0)
    if bad.any():
        rep.add("error", "OHLC_INVALID", "Порушення OHLC (high<max(O,C), low>min(O,C) або ціна ≤ 0)",
                int(bad.sum()), df.index[bad][:5])
    # 2. час
    idx = df.index
    dup = idx.duplicated()
    if dup.any():
        rep.add("error", "TIME_DUPLICATE", "Дублікати часу відкриття", int(dup.sum()), idx[dup][:5])
    dns = np.diff(ns_array(idx))
    back = dns <= 0
    neg = dns < 0
    if neg.any():
        rep.add("error", "TIME_NOT_MONOTONIC", "Час не монотонний (назад)", int(neg.sum()), idx[1:][neg][:5])
    # 3. digits
    if raw_path is not None:
        n_bad, ex = validate_price_precision(raw_path, spec.digits)
        if n_bad:
            rep.add("error", "PRICE_DIGITS", f"Більше {spec.digits} знаків після крапки", n_bad, ex)
    # 4. розриви (попередження): > max_gap_bars·TF, окрім вихідних
    if len(idx) > 1 and not back.any():
        step = TF_SECONDS[tf]
        gaps = np.diff(ns_array(idx)) / 1e9
        w = idx[:-1].weekday.to_numpy()
        days = (idx[1:].floor("D") - idx[:-1].floor("D")).days.to_numpy()
        spans_weekend = (w <= 5) & (w + days >= 5)
        big = (gaps > max(max_gap_bars * step, SESSION_BREAK_SEC)) & ~spans_weekend
        if big.any():
            rep.add("warn", "DATA_GAP", f"Розрив > {max_gap_bars}·{tf} у робочі дні (свята/пропуски)",
                    int(big.sum()), idx[:-1][big][:5])
    return rep


def validate_d1(d1: pd.DataFrame, symbol: str) -> ValidationReport:
    """R2/R13: усі D1-бари о 00:00; розподіл кількості барів на тиждень; неділя."""
    rep = ValidationReport(symbol, "D1")
    notmid = d1.index[(d1.index.hour != 0) | (d1.index.minute != 0)]
    if len(notmid):
        rep.add("error", "D1_NOT_MIDNIGHT",
                "D1-бар не о 00:00 → офсет EA ≠ 0 або нестандартна межа доби брокера. Поставте InpBrokerGMTOffsetHours=0",
                len(notmid), notmid[:5])
    sundays = d1.index[d1.index.weekday == 6]
    if len(sundays):
        rep.add("info", "D1_SUNDAY", "Є D1-бари в неділю — будуть злиті з понеділком", len(sundays), sundays[:3])
    work = d1[d1.index.weekday < 5]
    iso = work.index.to_period("W-SUN")
    per_week = work.groupby(iso).size()
    if len(per_week) > 2:
        per_week = per_week.iloc[1:-1]            # крайні тижні неповні
    dist = per_week.value_counts().sort_index().to_dict()
    rep.stats["d1_per_week"] = {int(k): int(v) for k, v in dist.items()}
    rep.stats["d1_weeks_total"] = int(per_week.size)
    rep.stats["d1_weeks_5"] = int((per_week == 5).sum())
    over = int((per_week > 5).sum())
    if over:
        rep.add("error", "D1_WEEK_COUNT", "Тижні з > 5 D1-барами у будні", over)
    short = int((per_week < 5).sum())
    if short:
        rep.add("info", "D1_SHORT_WEEKS", "Тижні з < 5 D1-барами (свята); не помилка, якщо H1-даних у ці дні немає", short)
    return rep


def validate_symbol(data_dir, symbol: str, spec: SymbolSpec, d1_match_min: float = 0.995,
                    max_gap_bars: int = 4, data=None) -> dict:
    """Повна валідація символу: M15/H1/D1 + D1(EA) ↔ D1(з H1). Повертає {tf: report, 'D1x': report}."""
    from data.loader import load_symbol
    data = data or load_symbol(data_dir, symbol, retries=1, debounce_ms=0)
    out = {}
    for tf, df in (("M15", data.m15), ("H1", data.h1), ("D1", data.d1)):
        out[tf] = validate_frame(df, tf, spec, symbol, csv_path(data_dir, symbol, tf), max_gap_bars)
    d1r = validate_d1(data.d1, symbol)
    out["D1"].issues += d1r.issues
    out["D1"].stats.update(d1r.stats)
    ratio, diff = compare_d1(data.d1, h1_to_d1(data.h1), tol=spec.point_size * 0.5)
    # D1 має містити кожен день, за який є H1-дані (крім поточного, ще не закритого). Свята без H1 — не помилка.
    h1_days = set(data.h1.index.floor("D"))
    h1_days.discard(max(h1_days))
    miss = sorted(h1_days - set(data.d1.index))
    if miss:
        out["D1"].add("error", "D1_MISSING", "Є дні з H1-даними, але без D1-бару", len(miss), miss[:5])
    out["D1"].stats["d1_missing_days"] = len(miss)
    x = ValidationReport(symbol, "D1x")
    x.stats.update({"match_ratio": ratio, "mismatch_days": len(diff)})
    if ratio < d1_match_min:
        x.add("error", "D1_H1_MISMATCH", f"D1(EA) ↔ агрегація H1: збіг {ratio:.2%} < {d1_match_min:.1%}",
              len(diff), diff.index[:5])
    elif len(diff):
        x.add("warn", "D1_H1_MISMATCH", f"Є розбіжні дні ({len(diff)}), збіг {ratio:.2%}", len(diff), diff.index[:5])
    out["D1x"] = x
    return out
