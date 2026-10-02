import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config import load_config  # noqa: E402
from tools.make_synth_data import generate  # noqa: E402


@pytest.fixture(scope="session")
def cfg():
    return load_config(ROOT / "config" / "settings.yaml")


@pytest.fixture(scope="session")
def data_dir(tmp_path_factory, cfg):
    d = tmp_path_factory.mktemp("data")
    generate(d, cfg, ["EURUSD", "GBPJPY", "XAUUSD"], "2026-08-03", "2026-09-30")
    return d
