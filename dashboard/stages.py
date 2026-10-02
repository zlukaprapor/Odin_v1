"""Спільна компонента вкладки етапу (ТЗ §5.0): шапка · чек-лист · віджети · живий потік · «Прийняти етап»."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from analytics.stagecheck import CHECKLISTS, CheckResult, accept_stage, can_accept, run_stage, save_results
from dashboard import db
from store.sqlite import Store

STAGE_INFO = {
    "S0": ("Фундамент", "Дані з EA читаються, валідуються й проходять бар-бар'єр; кожен бар лишає слід у bar_trace; replay і live — один код-шлях.",
           "data/*, core/*, pipeline/*, store/*, tools/*"),
    "S1": ("Рівні (Level Lab)", "Ключові точки, рівні D1+H1, сила σ, пісочниця ε, розмітка.", "levels/*"),
    "S2": ("Контекст дня", "ATR_D, зона, тренд, gas-tank, придатність інструменту.", "context/*"),
    "S3": ("Відбій наскрізно", "БСУ/БПУ1/БПУ2, планувальник entry/SL/TP, fillsim, воронка, PnL.", "patterns/*, trade/*"),
    "S4": ("Paper + варіанти", "Живі дані, shadow-варіанти, hot-reload.", "pipeline/live_runner.py"),
    "S5": ("Ризик", "Ліміти, 3 збитки → стоп, групи, сесії, blackout.", "portfolio/*, filters/*"),
    "S6": ("Micro-live / EA v4", "ea_bridge, відкладені ордери, слідж, kill-switch, gate.", "broker/*, ea/*"),
    "S7": ("Решта патернів", "fb_1bar → breakout → fb_2bar → fb_nbar, по одному.", "patterns/*"),
    "S8": ("Калібрування", "Sweep, walk-forward, OOS, логістична калібровка.", "analytics/*"),
}
ICON = {"PASS": "✅", "FAIL": "❌", "PENDING": "⏳", "MANUAL": "🖐", "TODO": "▫️"}


def _stream(db_path, stage: str):
    sym = st.text_input("Символ (порожньо = усі)", key=f"sym_{stage}")
    res = st.selectbox("Результат", ["усі", "ok", "rejected", "error"], key=f"res_{stage}")
    sql, args = "SELECT id, ts, symbol, bar_time, module, result, reason_code, reason FROM events WHERE stage=?", [stage]
    if sym:
        sql += " AND symbol=?"; args.append(sym.upper())
    if res != "усі":
        sql += " AND result=?"; args.append(res)
    df = db.q(db_path, sql + " ORDER BY id DESC LIMIT 200", tuple(args))
    st.dataframe(df, use_container_width=True, hide_index=True) if not df.empty else st.caption("Подій цього етапу ще немає.")


def render_stage_tab(stage: str, ctx: dict, widgets=None):
    title, desc, modules = STAGE_INFO[stage]
    implemented = stage in ctx["implemented"]
    status = db.stage_status(ctx["db"], stage) if implemented else "⚪ не розпочато"
    st.subheader(f"{stage} · {title}  —  {status}")
    st.caption(desc + f"  ·  модулі: {modules}")

    # ---- чек-лист Live-перевірок ----
    st.markdown("**Live-перевірки (§7.0)**")
    if implemented:
        if st.button("Запустити автоперевірки", key=f"run_{stage}"):
            store = Store(ctx["db"])
            res = run_stage(stage, ctx["cfg"], ctx["data_dir"], store, None, 3)
            save_results(store, stage, res)
            store.close()
        rows = db.q(ctx["db"], "SELECT * FROM stage_check_results WHERE stage=? AND run_ts=(SELECT MAX(run_ts) FROM stage_check_results WHERE stage=?)", (stage, stage))
        got = {r["check_id"]: r for r in rows.to_dict("records")} if not rows.empty else {}
    else:
        got = {}
    results: list[CheckResult] = []
    for cid, name, kind, crit in CHECKLISTS[stage]:
        r = got.get(cid)
        status_c = r["status"] if r else ("TODO" if not implemented else "PENDING")
        results.append(CheckResult(cid, name, kind, status_c, (r or {}).get("value", ""), crit, (r or {}).get("detail", "")))
        c1, c2 = st.columns([1, 6])
        c1.write(f"{ICON.get(status_c, '')} {status_c}")
        c2.write(f"**{name}** [{kind}] — {crit}")
        if r and r.get("detail"):
            with c2.expander("деталі"):
                st.text(r["detail"])
        if kind == "M" and implemented:
            note = c2.text_input("нотатка", key=f"note_{cid}", label_visibility="collapsed")
            if c2.checkbox("✔ підтверджую", key=f"chk_{cid}"):
                s = Store(ctx["db"]); s.execute("INSERT OR REPLACE INTO stage_checks VALUES(?,?,?,?,datetime('now'))", (stage, cid, "PASS", note)); s.close()

    # ---- віджети етапу ----
    if widgets:
        st.divider(); widgets(ctx)

    # ---- живий потік ----
    st.divider(); st.markdown("**Живий потік етапу**")
    frag = st.fragment(run_every=5)(lambda: _stream(ctx["db"], stage)) if hasattr(st, "fragment") else (lambda: _stream(ctx["db"], stage))
    frag()

    # ---- прийняття ----
    st.divider()
    ok = implemented and can_accept(results)
    if st.button("Прийняти етап", key=f"accept_{stage}", disabled=not ok,
                 help="Активна, коли всі обов'язкові перевірки ✔ (P10)"):
        s = Store(ctx["db"])
        done = accept_stage(s, ctx["cfg"], stage, results)
        s.close()
        st.success("Етап прийнято; наступний вмикається після його реалізації." if done else "Не всі перевірки PASS.")
