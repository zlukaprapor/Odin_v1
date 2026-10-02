from __future__ import annotations

import time

import pandas as pd
import streamlit as st

from core.config import risk_units_check
from dashboard import db


def render(ctx):
    cfg, dbp = ctx["cfg"], ctx["db"]
    st.subheader("Огляд")
    c1, c2, c3 = st.columns(3)
    nbars = db.q(dbp, "SELECT COUNT(*) n FROM bar_trace")
    c1.metric("Барів у bar_trace", int(nbars["n"][0]) if not nbars.empty else 0)
    errs = db.q(dbp, "SELECT COUNT(*) n FROM events WHERE result='error'")
    c2.metric("Помилок даних", int(errs["n"][0]) if not errs.empty else 0)
    hb = db.q(dbp, "SELECT value FROM runtime_flags WHERE key='s0_live_heartbeat'")
    age = f"{time.time() - float(hb['value'][0]):.0f} с тому" if not hb.empty else "live-цикл не запущено"
    c3.metric("Heartbeat live", age)

    st.markdown("**Керування · ризик (R3)**")
    chk = risk_units_check(cfg)
    st.write(f"R_trade = daily_risk_pct / trades_per_day = **{chk['r_trade_pct']:.4g} %** · "
             f"ea.risk_percent (дзеркало InpRiskPercent) = **{chk['ea_risk_percent']:.4g} %** → "
             + ("✅ збігаються" if chk["ok"] else f"❌ {chk['hint']}"))
    st.caption(f"Режим за замовчуванням: {cfg.raw['meta']['mode_default']} · стадії: {cfg.stages_enabled} · config {cfg.version} · "
               "стоп-кнопка й перемикання режимів з'являться на S5/S6.")

    st.markdown("**Health**")
    last = db.q(dbp, "SELECT symbol, MAX(bar_time) last_bar, COUNT(*) bars, SUM(last_result='error') errors FROM bar_trace GROUP BY symbol")
    st.dataframe(last, hide_index=True, use_container_width=True) if not last.empty else st.caption("Даних ще немає: запустіть replay_cli або tools.s0_live.")
