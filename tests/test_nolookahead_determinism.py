"""P3 (no-lookahead) і P4 (детермінізм/consistency) — DoD S0."""
import numpy as np
import pandas as pd

from core.timeutil import format_bar_time
from data.feed import HistoryFeed
from data.loader import load_symbol
from pipeline.pipeline import Pipeline
from pipeline.replay import build_feed, run_replay
from store.events import MemorySink
from store.sqlite import Store


def _run_bar(cfg, feed, t, level="full"):
    sink = MemorySink()
    Pipeline(cfg, sink, mode="replay", trace_level=level).process_bar("EURUSD", feed, t)
    return [(e.module, e.result, e.reason_code, e.inputs, e.checks) for e in sink.events], \
           [(x.funnel, x.last_module, x.last_result, x.last_reason_code) for x in sink.traces]


def test_future_garbage_does_not_change_bar(cfg, data_dir):
    d = load_symbol(data_dir, "EURUSD", 1, 0)
    full = HistoryFeed(d.m15, d.h1, d.d1)
    rng = np.random.default_rng(1)
    for i in rng.choice(np.arange(500, len(d.m15) - 10), 12, replace=False):
        t = d.m15.index[i]
        tc = t + pd.Timedelta(minutes=15)
        # відрізати майбутнє: лишити лише бари, ЗАКРИТІ до tc
        m15 = d.m15[d.m15.index <= t]
        h1 = d.h1[d.h1.index + pd.Timedelta(hours=1) <= tc]
        d1 = d.d1[d.d1.index + pd.Timedelta(days=1) <= tc]
        cut = HistoryFeed(m15, h1, d1)
        # а в повній версії — зіпсувати майбутні бари
        m15b, h1b, d1b = d.m15.copy(), d.h1.copy(), d.d1.copy()
        px = ["open", "high", "low", "close"]
        m15b.loc[m15b.index > t, px] = 9.9
        m15b.loc[m15b.index > t, "spread"] = 9999
        h1b.loc[h1b.index + pd.Timedelta(hours=1) > tc, px] = 9.9
        d1b.loc[d1b.index + pd.Timedelta(days=1) > tc, px] = 9.9
        dirty = HistoryFeed(m15b, h1b, d1b)
        a, b, c = _run_bar(cfg, full, t), _run_bar(cfg, cut, t), _run_bar(cfg, dirty, t)
        assert a == b == c, f"lookahead на барі {format_bar_time(t)}"


def test_replay_twice_identical(cfg, data_dir):
    dumps = []
    for _ in range(2):
        st = Store(":memory:")
        run_replay(cfg, "EURUSD", data_dir, st, "2026-09-01", "2026-09-12", trace_level="full")
        dumps.append((st.query("SELECT variant,mode,symbol,bar_time,funnel_json,last_module,last_result,last_reason_code,meta_json FROM bar_trace ORDER BY bar_time"),
                      st.query("SELECT ts,symbol,bar_time,stage,module,result,reason_code,inputs_json,checks_json FROM events ORDER BY bar_time,id")))
    assert [tuple(r) for r in dumps[0][0]] == [tuple(r) for r in dumps[1][0]]
    assert [tuple(r) for r in dumps[0][1]] == [tuple(r) for r in dumps[1][1]]
    assert len(dumps[0][0]) > 500


def test_mid_run_restart_same_result(cfg, data_dir):
    """Рестарт посеред періоду (два replay-проходи підряд) дає той самий bar_trace, що й суцільний (P4)."""
    a = Store(":memory:")
    run_replay(cfg, "EURUSD", data_dir, a, "2026-09-01", "2026-09-10")
    b = Store(":memory:")
    run_replay(cfg, "EURUSD", data_dir, b, "2026-09-01", "2026-09-05")
    run_replay(cfg, "EURUSD", data_dir, b, "2026-09-06", "2026-09-10")
    sql = "SELECT bar_time,funnel_json,last_module,last_result FROM bar_trace ORDER BY bar_time"
    assert [tuple(r) for r in a.query(sql)] == [tuple(r) for r in b.query(sql)]
