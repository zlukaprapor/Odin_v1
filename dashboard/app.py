"""Streamlit-дашборд (Stage Board, ТЗ §5.0). Запуск: streamlit run dashboard/app.py
Читає лише артефакти (SQLite, CSV) — піднімається на порожніх таблицях без падіння."""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st

from core.config import ALL_STAGES, load_config
from dashboard.pages import overview, s0_data, s1_levels
from dashboard.stages import STAGE_INFO, render_stage_tab
from pipeline.pipeline import IMPLEMENTED_STAGES
from tools.common import resolve_config, resolve_path


def main():
    st.set_page_config(page_title="Gerchik Signal Engine", layout="wide")
    cfg_path = os.environ.get("GSE_CONFIG", "base")
    cfg = load_config(resolve_config(cfg_path))
    ctx = {"cfg": cfg, "implemented": IMPLEMENTED_STAGES,
           "db": str(resolve_path(os.environ.get("GSE_DB", cfg.get("paths.db")))),
           "data_dir": str(resolve_path(os.environ.get("GSE_DATA_DIR", cfg.get("paths.data_dir"))))}
    st.title("Gerchik Signal Engine")
    st.caption(f"config {cfg.version} · БД: {ctx['db']} · дані: {ctx['data_dir']}")
    tabs = st.tabs(["Огляд"] + [f"{s} {STAGE_INFO[s][0].split(' ')[0]}" for s in ALL_STAGES])
    with tabs[0]:
        overview.render(ctx)
    for tab, stage in zip(tabs[1:], ALL_STAGES):
        with tab:
            render_stage_tab(stage, ctx, widgets={"S0": s0_data.widgets, "S1": s1_levels.widgets}.get(stage))


main()
