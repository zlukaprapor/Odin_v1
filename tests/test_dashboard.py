"""AppTest на порожній і наповненій БД (ТЗ §8): дашборд піднімається без падіння."""
import os
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

from pipeline.replay import run_replay
from store.sqlite import Store

APP = str(Path(__file__).resolve().parent.parent / "dashboard" / "app.py")


def _run(db, data):
    os.environ["GSE_DB"], os.environ["GSE_DATA_DIR"] = str(db), str(data)
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    return at


def test_empty_db_and_no_data(tmp_path):
    at = _run(tmp_path / "none.db", tmp_path / "nodata")
    assert not at.exception, at.exception
    assert len(at.tabs) == 10                                     # Огляд + S0..S8


def test_filled_db(cfg, data_dir, tmp_path):
    db = tmp_path / "e.db"
    st = Store(db)
    run_replay(cfg, "EURUSD", data_dir, st, "2026-09-01", "2026-09-05", trace_level="full")
    st.close()
    at = _run(db, data_dir)
    assert not at.exception, at.exception
    text = " ".join(m.value for m in at.markdown) + " ".join(s.value for s in at.subheader)
    assert "S0 · Фундамент" in text and "🟡 дані течуть" in text
    # кнопка «Прийняти етап» неактивна, поки перевірки не зелені
    btns = {b.key: b for b in at.button}
    assert btns["accept_S0"].disabled
    btns["run_S0"].click(); at.run()
    assert not at.exception, at.exception
