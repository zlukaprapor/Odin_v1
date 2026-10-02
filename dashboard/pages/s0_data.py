from __future__ import annotations

import os
import time
from pathlib import Path

import pandas as pd
import streamlit as st

from core.timeutil import TF_SECONDS
from dashboard import db
from data.loader import csv_path, load_symbol
from data.resample import compare_d1, h1_to_d1
from data.validator import validate_symbol


@st.cache_data(show_spinner=False)
def _validate(data_dir: str, symbol: str, mtimes: tuple, _cfg):
    spec = _cfg.symbols[symbol]
    data = load_symbol(data_dir, symbol, retries=1, debounce_ms=0)
    rep = validate_symbol(data_dir, symbol, spec, data=data)
    ratio, diff = compare_d1(data.d1, h1_to_d1(data.h1), spec.point_size * 0.5)
    return rep, ratio, diff


def _health(ctx):
    rows = []
    for sym in ctx["cfg"].symbols:
        for tf in ("M15", "H1", "D1"):
            p = csv_path(ctx["data_dir"], sym, tf)
            if p.exists():
                rows.append({"символ": sym, "ТФ": tf, "файл": p.name, "вік, с": round(time.time() - os.stat(p).st_mtime), "розмір, КБ": os.stat(p).st_size // 1024})
            else:
                rows.append({"символ": sym, "ТФ": tf, "файл": "— немає —", "вік, с": None, "розмір, КБ": None})
    st.markdown("**Health даних**")
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    obs = db.q(ctx["db"], "SELECT symbol, tf, last_bar_time, ROUND(delta_sec,1) delta_sec FROM file_obs ORDER BY id DESC LIMIT 20")
    if not obs.empty:
        st.caption("Останні оновлення файлів (delta = mtime − закриття бару; зсув годинників враховує stage_check)")
        st.dataframe(obs, hide_index=True, use_container_width=True)
    lag = db.q(ctx["db"], "SELECT COUNT(*) n FROM bar_trace WHERE last_reason_code='DATA_LAG'")
    if not lag.empty:
        st.write(f"Барів із DATA_LAG: **{int(lag['n'][0])}**")


def _validator(ctx):
    st.markdown("**Звіт валідатора · D1(EA) ↔ D1(з H1) · D1 на тиждень**")
    sym = st.selectbox("Символ", list(ctx["cfg"].symbols), key="s0_val_sym")
    files = [csv_path(ctx["data_dir"], sym, tf) for tf in ("M15", "H1", "D1")]
    if not all(f.exists() for f in files):
        st.info("CSV цього символу ще немає в теці даних."); return
    try:
        rep, ratio, diff = _validate(str(ctx["data_dir"]), sym, tuple(os.stat(f).st_mtime for f in files), ctx["cfg"])
    except Exception as e:
        st.error(f"Не вдалося прочитати/провалідувати: {e}"); return
    issues = [{"ТФ": r.tf, "рівень": i.level, "код": i.code, "опис": i.message, "шт.": i.count, "приклади": ", ".join(i.examples)}
              for r in rep.values() for i in r.issues]
    st.dataframe(pd.DataFrame(issues) if issues else pd.DataFrame({"результат": ["0 зауважень"]}), hide_index=True, use_container_width=True)
    st.write(f"D1(EA) ↔ агрегація H1: збіг **{ratio:.2%}** (поріг 99.5%)")
    if not diff.empty:
        st.dataframe(diff, use_container_width=True)
    dist = rep["D1"].stats.get("d1_per_week", {})
    if dist:
        st.bar_chart(pd.Series(dist, name="тижнів").rename_axis("D1-барів на тиждень"))


def _inspector(ctx):
    st.markdown("**Bar Inspector**")
    c1, c2 = st.columns([1, 3])
    sym = c1.selectbox("Символ", list(ctx["cfg"].symbols), key="bi_sym")
    bars = db.q(ctx["db"], "SELECT bar_time FROM bar_trace WHERE symbol=? ORDER BY bar_time DESC LIMIT 500", (sym,))
    if bars.empty:
        st.caption("bar_trace порожній: запустіть replay_cli."); return
    times = list(bars["bar_time"])
    key = f"bi_idx_{sym}"
    st.session_state.setdefault(key, 0)
    n1, n2, _ = c2.columns([1, 1, 6])
    if n1.button("◀", key=f"bi_prev_{sym}"):
        st.session_state[key] = min(st.session_state[key] + 1, len(times) - 1)
    if n2.button("▶", key=f"bi_next_{sym}"):
        st.session_state[key] = max(st.session_state[key] - 1, 0)
    t = c2.selectbox("Бар (час відкриття)", times, index=st.session_state[key], key=f"bi_sel_{sym}")
    tid = f"{sym}|M15|{t}"
    tr = db.q(ctx["db"], "SELECT * FROM bar_trace WHERE trace_id=? LIMIT 1", (tid,))
    ev = db.q(ctx["db"], "SELECT stage, module, result, reason_code, reason, inputs_json, checks_json FROM events WHERE trace_id=? ORDER BY id", (tid,))
    if not tr.empty:
        import json
        st.write("Воронка:", json.loads(tr["funnel_json"][0]))
        st.write(f"Остання ланка: **{tr['last_module'][0]}** → {tr['last_result'][0]} {tr['last_reason_code'][0] or ''}")
    if ev.empty:
        st.caption("Подій на цьому барі немає на рівні trace_level (replay пише лише відсіви/помилки). Для повного трейсу: tools.explain.")
    else:
        st.dataframe(ev, hide_index=True, use_container_width=True)
    if st.button("Виконати explain", key="bi_explain"):
        from tools.explain import explain
        try:
            st.code(explain(ctx["cfg"], sym, t, ctx["data_dir"], color=False))
        except Exception as e:
            st.error(str(e))


def widgets(ctx):
    _health(ctx); st.divider(); _validator(ctx); st.divider(); _inspector(ctx)
