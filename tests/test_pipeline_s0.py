"""DoD S0: replay за місяць бар-за-баром пише bar_trace; немає «мовчазних дір»; explain; бар-бар'єр; live-цикл."""
import json
import os
import shutil
import time

import pandas as pd
import pytest

from core.timeutil import parse_bar_time
from data.barrier import barrier_check
from data.feed import HistoryFeed
from data.loader import csv_path, load_symbol
from data.watcher import S0Live
from pipeline.pipeline import FUNNEL_KEYS
from pipeline.replay import run_replay
from store.sqlite import Store
from tools.explain import explain
from tools.make_synth_data import generate


def test_replay_month_one_trace_per_bar(cfg, data_dir):
    st = Store(":memory:")
    stats = run_replay(cfg, "EURUSD", data_dir, st, "2026-09-01", "2026-09-30")
    n = st.query("SELECT COUNT(*) c, COUNT(DISTINCT trace_id) d FROM bar_trace")[0]
    assert stats.bars == n["c"] == n["d"] > 1900 and stats.errors == 0
    # воронка: на S0 кожен бар — рівно 1 «бар», інші ланки 0
    for r in st.query("SELECT funnel_json FROM bar_trace"):
        f = json.loads(r[0]); assert set(f) == set(FUNNEL_KEYS) and f["bars"] == 1 and sum(f.values()) == 1
    assert st.query("SELECT COUNT(*) FROM config_versions")[0][0] == 1


def test_all_symbols_replay(cfg, data_dir):
    st = Store(":memory:")
    for s in ("EURUSD", "GBPJPY", "XAUUSD"):
        assert run_replay(cfg, s, data_dir, st, "2026-09-01", "2026-09-15").errors == 0
    assert st.query("SELECT COUNT(DISTINCT symbol) FROM bar_trace")[0][0] == 3


def test_warmup_start_of_history_ok(cfg, data_dir):
    st = Store(":memory:")
    st_ = run_replay(cfg, "EURUSD", data_dir, st, "2026-08-03", "2026-08-05")     # перші бари: D1 ще немає (warmup)
    assert st_.errors == 0


def test_explain_full_chain(cfg, data_dir):
    out = explain(cfg, "EURUSD", "2026.09.17T17:15", data_dir, color=False)
    for s in ["S0 DATA", "S1 LEVELS", "S2 CTX", "S3 SETUP", "S4 PAPER", "S5 RISK", "S6 LIVE", "S7 PATTERNS", "S8 CALIB", "воронка:", "htf_stale=False"]:
        assert s in out
    assert "✔ ok" in out and "htf_barrier" in out


def test_barrier_detects_missing_htf(cfg, data_dir):
    d = load_symbol(data_dir, "EURUSD", 1, 0)
    t = parse_bar_time("2026.09.17T17:00")                     # закриття 17:15 → має бути закритий H1 16:00
    h1_short = d.h1[d.h1.index < pd.Timestamp("2026-09-17 16:00")]   # EA ще не оновив H1
    feed = HistoryFeed(d.m15, h1_short, d.d1)
    br = barrier_check(feed.view(feed.pos(t)))
    assert not br.ok and br.missing == ["H1"]
    d1_short = d.d1[d.d1.index < pd.Timestamp("2026-09-16")]
    feed2 = HistoryFeed(d.m15, d.h1, d1_short)
    assert barrier_check(feed2.view(feed2.pos(t))).missing == ["D1"]


def test_weekend_gap_is_not_lag(cfg, data_dir):
    d = load_symbol(data_dir, "EURUSD", 1, 0)
    feed = HistoryFeed(d.m15, d.h1, d.d1)
    t = parse_bar_time("2026.09.14T00:00")                     # понеділок 00:00 — неділі й суботи немає
    assert barrier_check(feed.view(feed.pos(t))).ok


def test_data_lag_event_in_pipeline(cfg, data_dir):
    from pipeline.pipeline import Pipeline
    from store.events import MemorySink
    d = load_symbol(data_dir, "EURUSD", 1, 0)
    feed = HistoryFeed(d.m15, d.h1[d.h1.index < pd.Timestamp("2026-09-17 16:00")], d.d1)
    sink = MemorySink()
    r = Pipeline(cfg, sink, mode="paper", trace_level="funnel").process_bar("EURUSD", feed, parse_bar_time("2026.09.17T17:00"))
    assert r.htf_stale and not r.order_allowed
    assert sink.events[0].reason_code == "DATA_LAG" and sink.traces[0].last_reason_code == "DATA_LAG"   # помилка пишеться навіть на рівні funnel


def test_live_loop_new_bar_and_lag(cfg, tmp_path):
    """S0Live: нові бари підхоплюються; якщо H1 запізнюється — чекаємо, а після таймауту DATA_LAG і htf_stale."""
    generate(tmp_path, cfg, ["EURUSD"], "2026-08-03", "2026-09-16")
    full = tmp_path / "full"; generate(full, cfg, ["EURUSD"], "2026-08-03", "2026-09-17")
    d1p = csv_path(tmp_path, "EURUSD", "D1")                              # EA ще не дописав D1 за 16-те
    lines = d1p.read_text().splitlines()
    d1p.write_text("\n".join(lines[:-1]) + "\n")
    st = Store(":memory:")
    live = S0Live(cfg, tmp_path, st, ["EURUSD"], debounce_ms=0)
    now = 1_000_000.0
    assert live.step(now) == 0                                           # стартовий стан, без «подій»
    # 17-го: EA дописав M15 до 00:00..., але H1/D1 ще старі
    m15 = pd.read_csv(csv_path(full, "EURUSD", "M15"))
    keep = m15[m15["datetime"] <= "2026.09.17T00:15"]
    keep.to_csv(csv_path(tmp_path, "EURUSD", "M15"), index=False)
    os.utime(csv_path(tmp_path, "EURUSD", "M15"), (now + 2, now + 2))
    n1 = live.step(now + 2)
    # D1 за 16-те закрито о 00:00 17-го, але у файлі його ще немає → бар чекає на HTF
    assert n1 == 0 and live.state["EURUSD"].waiting
    n2 = live.step(now + 2 + cfg.get("data.barrier_timeout_sec") + 1)    # таймаут → бар обробляється з DATA_LAG
    assert n2 >= 1
    row = st.query("SELECT last_reason_code, meta_json FROM bar_trace WHERE mode='paper' ORDER BY bar_time")[0]
    assert row[0] == "DATA_LAG" and json.loads(row[1])["htf_stale"] is True
    # EA дописав D1 → наступні бари вже без лагу
    for tf in ("D1", "H1"):
        shutil.copy(csv_path(full, "EURUSD", tf), csv_path(tmp_path, "EURUSD", tf))
        os.utime(csv_path(tmp_path, "EURUSD", tf), (now + 100, now + 100))
    keep2 = m15[m15["datetime"] <= "2026.09.17T01:00"]
    keep2.to_csv(csv_path(tmp_path, "EURUSD", "M15"), index=False)
    os.utime(csv_path(tmp_path, "EURUSD", "M15"), (now + 101, now + 101))
    assert live.step(now + 101) >= 1
    last = st.query("SELECT last_reason_code FROM bar_trace WHERE mode='paper' ORDER BY bar_time DESC LIMIT 1")[0][0]
    assert last is None
    assert st.query("SELECT COUNT(*) FROM file_obs")[0][0] >= 3
