"""stage_check S0 і «Прийняти етап» (P10)."""
import os

import pandas as pd

from analytics.stagecheck import accept_stage, can_accept, run_stage, save_results, latest_results
from data.loader import csv_path
from pipeline.pipeline import Pipeline
from pipeline.replay import build_feed
from store.events import SqliteSink
from store.sqlite import Store
from tools import stage_check
from tools.make_synth_data import generate


def _by(res):
    return {r.check_id: r for r in res}


def _seed_live(cfg, data_dir, store, n=30, lag=1.2, tz=7200.0, obs=25):
    feed, _, _ = build_feed(cfg, "EURUSD", data_dir, validate=False)
    sink = SqliteSink(store)
    pipe = Pipeline(cfg, sink, mode="paper", trace_level="full")
    idx = feed.df["M15"].index
    for t in idx[-n:]:
        pipe.process_bar("EURUSD", feed, t, meta={"lag_sec": 1.0})
    sink.flush()
    for tf in ("M15", "H1", "D1"):
        for k in range(obs):
            store.execute("INSERT INTO file_obs(symbol,tf,mtime_epoch,seen_epoch,last_bar_time,n_bars,delta_sec) VALUES('EURUSD',?,?,?,?,?,?)",
                          (tf, 0, 0, "x", 1, tz + lag))
    store.commit()


def test_s0_all_pass_with_live_data(cfg, data_dir):
    st = Store(":memory:")
    _seed_live(cfg, data_dir, st)
    res = _by(run_stage("S0", cfg, data_dir, st, ["EURUSD"]))
    assert {k: v.status for k, v in res.items()} == {k: "PASS" for k in res}, {k: (v.status, v.detail) for k, v in res.items()}
    assert "зсув годинників +2.00г" in res["s0.fresh"].detail          # годинник ПК на +2 год відносно сервера враховано


def test_freshness_fail_when_slow(cfg, data_dir):
    st = Store(":memory:")
    _seed_live(cfg, data_dir, st, lag=9.0)
    assert _by(run_stage("S0", cfg, data_dir, st, ["EURUSD"]))["s0.fresh"].status == "FAIL"


def test_pending_without_live_data(cfg, data_dir):
    st = Store(":memory:")
    r = _by(run_stage("S0", cfg, data_dir, st, ["EURUSD"]))
    assert r["s0.fresh"].status == r["s0.barrier"].status == r["s0.restart"].status == "PENDING"
    assert r["s0.valid"].status == "PASS" and not can_accept(list(r.values()))


def test_nonzero_ea_offset_fails_time_check(cfg, tmp_path):
    generate(tmp_path, cfg, ["EURUSD"], "2026-08-03", "2026-09-04")
    p = csv_path(tmp_path, "EURUSD", "D1")
    lines = p.read_text().splitlines()
    p.write_text("\n".join([lines[0]] + [x.replace("T00:00", "T22:00") for x in lines[1:]]) + "\n")
    r = _by(run_stage("S0", cfg, tmp_path, Store(":memory:"), ["EURUSD"]))
    assert r["s0.time"].status == "FAIL" and "00:00" in r["s0.time"].detail


def test_restart_detects_changed_history(cfg, tmp_path):
    generate(tmp_path, cfg, ["EURUSD"], "2026-08-03", "2026-09-04")
    st = Store(":memory:")
    _seed_live(cfg, tmp_path, st)
    st.execute("UPDATE bar_trace SET funnel_json='{\"bars\": 5}' WHERE bar_time=(SELECT MAX(bar_time) FROM bar_trace)")
    st.commit()
    assert _by(run_stage("S0", cfg, tmp_path, st, ["EURUSD"]))["s0.restart"].status == "FAIL"


def test_accept_requires_all_pass_and_enables_next(cfg, data_dir):
    st = Store(":memory:")
    res = run_stage("S0", cfg, data_dir, st, ["EURUSD"])
    assert not accept_stage(st, cfg, "S0", res)                          # є PENDING
    _seed_live(cfg, data_dir, st)
    res = run_stage("S0", cfg, data_dir, st, ["EURUSD"])
    save_results(st, "S0", res)
    assert len(latest_results(st, "S0")) == 7
    assert accept_stage(st, cfg, "S0", res)
    assert st.query("SELECT stage FROM stage_acceptance")[0][0] == "S0"
    assert "S1" in st.query("SELECT value FROM runtime_flags WHERE key='accepted_next'")[0][0]


def test_unimplemented_stage_is_todo(cfg, data_dir):
    res = run_stage("S1", cfg, data_dir, Store(":memory:"), ["EURUSD"])
    assert {r.status for r in res} == {"TODO"}


def test_cli_exit_codes(cfg, data_dir, tmp_path, capsys):
    db = tmp_path / "x.db"
    rc = stage_check.main(["S0", "--symbol", "EURUSD", "--data-dir", str(data_dir), "--db", str(db), "--no-color"])
    assert rc == 3                                                       # PENDING без FAIL
    assert stage_check.main(["S1", "--data-dir", str(data_dir), "--db", str(db), "--no-color"]) == 3
    bad = tmp_path / "bad"; generate(bad, cfg, ["EURUSD"], "2026-08-03", "2026-09-04")
    p = csv_path(bad, "EURUSD", "D1"); L = p.read_text().splitlines()
    p.write_text("\n".join([L[0]] + [x.replace("T00:00", "T03:00") for x in L[1:]]) + "\n")
    assert stage_check.main(["S0", "--symbol", "EURUSD", "--data-dir", str(bad), "--db", str(db), "--no-color"]) == 1


def test_freshness_single_outlier_does_not_fail_but_stable_slowness_does(cfg, data_dir):
    st = Store(":memory:")
    _seed_live(cfg, data_dir, st)
    st.execute("UPDATE file_obs SET delta_sec=delta_sec+14 WHERE id=(SELECT MAX(id) FROM file_obs WHERE tf='M15')")   # один пік +14 с
    st.commit()
    assert _by(run_stage("S0", cfg, data_dir, st, ["EURUSD"]))["s0.fresh"].status == "PASS"
    st2 = Store(":memory:")
    _seed_live(cfg, data_dir, st2, lag=9.0)
    assert _by(run_stage("S0", cfg, data_dir, st2, ["EURUSD"]))["s0.fresh"].status == "FAIL"


def test_freshness_pending_with_few_observations(cfg, data_dir):
    st = Store(":memory:")
    _seed_live(cfg, data_dir, st, obs=7)
    assert _by(run_stage("S0", cfg, data_dir, st, ["EURUSD"]))["s0.fresh"].status == "PENDING"


def test_freshness_market_breaks_excluded_but_frequent_gaps_fail(cfg, data_dir):
    st = Store(":memory:")
    _seed_live(cfg, data_dir, st, obs=40)
    st.execute("UPDATE file_obs SET delta_sec=delta_sec+7200 WHERE id IN (SELECT id FROM file_obs WHERE tf='H1' LIMIT 3)")   # 3 розриви з 40
    st.commit()
    r = _by(run_stage("S0", cfg, data_dir, st, ["EURUSD"]))["s0.fresh"]
    assert r.status == "PASS" and "розривів/збоїв" in r.detail
    st.execute("UPDATE file_obs SET delta_sec=delta_sec+7200 WHERE id IN (SELECT id FROM file_obs WHERE tf='H1' LIMIT 20)")  # 50% — це вже системна проблема
    st.commit()
    assert _by(run_stage("S0", cfg, data_dir, st, ["EURUSD"]))["s0.fresh"].status == "FAIL"
