import copy

import pytest

from core.config import ConfigError, config_hash, risk_units_check, validate
from core.reasons import REASONS, is_valid


def test_loads_and_version_stable(cfg):
    assert cfg.version.startswith("v-") and cfg.version == config_hash(copy.deepcopy(cfg.raw))
    assert cfg.stages_enabled == ["S0"]


def test_risk_units_ok(cfg):
    r = risk_units_check(cfg)
    assert r["ok"] and r["r_trade_pct"] == pytest.approx(0.25)


def test_risk_units_fraction_mistake_detected(cfg):
    raw = copy.deepcopy(cfg.raw)
    raw["ea"]["risk_percent"] = 0.0025          # R3: частка замість відсотків
    from core.config import Config
    r = risk_units_check(Config(raw, "x"))
    assert not r["ok"] and "ЧАСТКА" in r["hint"]


def test_validate_catches_unit_errors(cfg):
    raw = copy.deepcopy(cfg.raw)
    raw["money"]["daily_risk_pct"] = 150
    raw["risk"]["luft_frac"] = 20
    raw["levels"]["eps_mode"] = "nope"
    errs = " | ".join(validate(raw))
    assert "daily_risk_pct" in errs and "luft_frac" in errs and "eps_mode" in errs


def test_time_policy_enforced(cfg):
    raw = copy.deepcopy(cfg.raw)
    raw["time"]["mode"] = "utc"
    assert any("server" in e for e in validate(raw))


def test_reason_codes_closed_list():
    assert is_valid("DATA_LAG") and is_valid(None) and not is_valid("MADE_UP")
    for code in ("LEVEL_NONE_NEAR", "ATR_LT_5_STOPS", "GAS_TANK_LOW", "RR_LT_3", "AMBIGUOUS_CANDIDATES"):
        assert code in REASONS
