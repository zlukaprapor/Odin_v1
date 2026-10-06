import shutil

import pandas as pd
import pytest

from core.units import SymbolSpec
from data.loader import DataError, csv_path, read_csv
from data.resample import compare_d1, h1_to_d1, merge_sunday_into_monday
from data.validator import validate_symbol
from tools.make_synth_data import generate

SPEC = SymbolSpec("EURUSD", 0.00001, 0.0001, 5, 0.005)


@pytest.fixture()
def d(tmp_path, cfg):
    generate(tmp_path, cfg, ["EURUSD"], "2026-08-03", "2026-09-04")
    return tmp_path


def codes(rep):
    return {i.code for r in rep.values() for i in r.issues if i.level == "error"}


def test_clean_data_passes(d):
    rep = validate_symbol(d, "EURUSD", SPEC)
    assert codes(rep) == set()
    assert rep["D1x"].stats["match_ratio"] == 1.0


def _edit(path, fn):
    lines = path.read_text().splitlines()
    path.write_text("\n".join(fn(lines)) + "\n")


def test_ohlc_violation(d):
    p = csv_path(d, "EURUSD", "M15")
    _edit(p, lambda L: L[:5] + [L[5].replace(L[5].split(",")[2], "0.50000", 1)] + L[6:])   # high ≪ open
    assert "OHLC_INVALID" in codes(validate_symbol(d, "EURUSD", SPEC))


def test_duplicate_and_nonmonotonic(d):
    p = csv_path(d, "EURUSD", "M15")
    _edit(p, lambda L: L[:10] + [L[9]] + L[10:])
    assert "TIME_DUPLICATE" in codes(validate_symbol(d, "EURUSD", SPEC))
    p2 = csv_path(d, "EURUSD", "H1")
    _edit(p2, lambda L: L[:4] + [L[5], L[4]] + L[6:])
    assert "TIME_NOT_MONOTONIC" in codes(validate_symbol(d, "EURUSD", SPEC))


def test_digits_violation(d):
    p = csv_path(d, "EURUSD", "M15")
    _edit(p, lambda L: L[:3] + [L[3].replace(L[3].split(",")[4], L[3].split(",")[4] + "7")] + L[4:])
    assert "PRICE_DIGITS" in codes(validate_symbol(d, "EURUSD", SPEC))


def test_d1_not_midnight_when_offset_nonzero(d):
    p = csv_path(d, "EURUSD", "D1")
    _edit(p, lambda L: [L[0]] + [x.replace("T00:00", "T02:00") for x in L[1:]])      # EA з InpBrokerGMTOffsetHours=-2
    assert "D1_NOT_MIDNIGHT" in codes(validate_symbol(d, "EURUSD", SPEC))


def test_d1_vs_h1_mismatch_detected(d):
    p = csv_path(d, "EURUSD", "D1")
    def bump(L):
        out = [L[0]]
        for k, row in enumerate(L[1:]):
            f = row.split(",")
            if k % 3 == 0:
                f[2] = f"{float(f[2]) + 0.005:.5f}"       # high зсунуто
            out.append(",".join(f))
        return out
    _edit(p, bump)
    assert "D1_H1_MISMATCH" in codes(validate_symbol(d, "EURUSD", SPEC))


def test_truncated_file_raises_dataerror(d):
    p = csv_path(d, "EURUSD", "M15")
    p.write_text(p.read_text()[:-15])                       # обірваний останній рядок
    with pytest.raises(DataError):
        read_csv(p, retries=2, debounce_ms=0)


def test_sunday_merge(cfg, tmp_path):
    generate(tmp_path, cfg, ["EURUSD"], "2026-08-02", "2026-09-04", sunday=True)
    d1 = read_csv(csv_path(tmp_path, "EURUSD", "D1"), 1, 0)
    assert (d1.index.weekday == 6).any()
    merged, ev = merge_sunday_into_monday(d1)
    assert not (merged.index.weekday == 6).any() and ev
    mon = pd.Timestamp(ev[0]["merged_into"])
    sun = pd.Timestamp(ev[0]["sunday"])
    assert merged.loc[mon, "open"] == d1.loc[sun, "open"]
    assert merged.loc[mon, "high"] == max(d1.loc[sun, "high"], d1.loc[mon, "high"])
    assert merged.loc[mon, "close"] == d1.loc[mon, "close"]
    rep = validate_symbol(tmp_path, "EURUSD", SPEC)           # Sunday-бари не є помилкою; D1(EA) = H1-агрегація
    assert codes(rep) == set() and rep["D1x"].stats["match_ratio"] == 1.0


def test_missing_d1_day_is_error_but_holiday_week_is_not(d):
    import pandas as pd
    p = csv_path(d, "EURUSD", "D1")
    L = p.read_text().splitlines()
    p.write_text("\n".join(L[:8] + L[9:]) + "\n")                  # вилучили один D1-день, H1 за нього є
    assert "D1_MISSING" in codes(validate_symbol(d, "EURUSD", SPEC))
    # свято: прибрати день і з H1/M15 → помилки немає
    day = L[8].split(",")[0][:10]
    for tf in ("M15", "H1", "D1"):
        q = csv_path(d, "EURUSD", tf)
        rows = [x for x in q.read_text().splitlines() if not x.startswith(day)]
        q.write_text("\n".join(rows) + "\n")
    assert "D1_MISSING" not in codes(validate_symbol(d, "EURUSD", SPEC))
