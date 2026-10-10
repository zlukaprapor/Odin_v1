"""Завантаження й валідація конфіга (ТЗ §6). config_version = хеш канонічного JSON (детермінований, P4)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .units import SymbolSpec

ALL_STAGES = ["S0", "S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"]
REQUIRED_TOP = ["meta", "paths", "timeframes", "time", "data", "pipeline", "symbols", "money", "ea"]
ENUMS = {
    ("levels", "eps_mode"): {"fixed_pips", "atr_frac", "points_legacy"},
    ("risk", "sl_mode"): {"percent", "fixed_pips", "atr_fraction"},
    ("risk", "sl_fallback"): {"reject", "use_calc"},
    ("tp", "mode"): {"fixed_rr", "next_level"},
    ("meta", "trace_level"): {"funnel", "setups", "full"},
}


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    raw: dict
    version: str
    path: str | None = None
    symbols: dict[str, SymbolSpec] = field(default_factory=dict)

    def get(self, dotted: str, default=None):
        cur = self.raw
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    @property
    def stages_enabled(self) -> list[str]:
        return list(self.raw["pipeline"]["stages_enabled"])

    @property
    def trace_level(self) -> str:
        return self.raw["meta"].get("trace_level", "full")


def config_hash(raw: dict) -> str:
    blob = json.dumps(raw, sort_keys=True, ensure_ascii=False, default=str)
    return "v-" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:8]


def _walk_units(node, path, errors):
    """*_pct — у відсотках [0..100]; *_frac — частки [0..1] (R3: різниця у 100×)."""
    if isinstance(node, dict):
        for k, v in node.items():
            _walk_units(v, f"{path}.{k}" if path else k, errors)
    elif isinstance(node, (list, tuple)):
        if path.endswith("_frac"):
            for x in node:
                if isinstance(x, (int, float)) and not 0 <= x <= 1:
                    errors.append(f"{path}: частка має бути в [0,1], отримано {x}")
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        if path.endswith("_pct") and not 0 <= node <= 100:
            errors.append(f"{path}: відсотки мають бути в [0,100], отримано {node}")
        if path.endswith("_frac") and not 0 <= node <= 1:
            errors.append(f"{path}: частка має бути в [0,1], отримано {node}")


def validate(raw: dict) -> list[str]:
    errors: list[str] = []
    if not isinstance(raw, dict):
        return ["конфіг має бути YAML-словником"]
    for k in REQUIRED_TOP:
        if k not in raw:
            errors.append(f"відсутня секція '{k}'")
    if errors:
        return errors
    for (sec, key), allowed in ENUMS.items():
        val = raw.get(sec, {}).get(key)
        if val is not None and val not in allowed:
            errors.append(f"{sec}.{key}={val!r}: допустимо {sorted(allowed)}")
    st = raw["pipeline"].get("stages_enabled", [])
    if not st or any(s not in ALL_STAGES for s in st):
        errors.append(f"pipeline.stages_enabled: непорожній підсписок {ALL_STAGES}")
    elif st[0] != "S0":
        errors.append("pipeline.stages_enabled має починатися з S0")
    for name, d in raw["symbols"].items():
        for k in ("point_size", "pip_size", "digits"):
            if k not in d:
                errors.append(f"symbols.{name}.{k} відсутнє")
        if {"point_size", "pip_size"} <= d.keys() and d["pip_size"] < d["point_size"]:
            errors.append(f"symbols.{name}: pip_size < point_size")
    if raw["money"].get("trades_per_day", 0) <= 0:
        errors.append("money.trades_per_day має бути > 0")
    if raw["time"].get("mode") != "server":
        errors.append("time.mode має бути 'server' (політика §2.1)")
    _walk_units(raw, "", errors)
    return errors


DEFAULTS_PATH = Path(__file__).resolve().parent.parent / "config" / "defaults.yaml"


def deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_config(path: str | Path, defaults: str | Path | None = DEFAULTS_PATH) -> Config:
    p = Path(path)
    raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    if defaults and Path(defaults).exists() and isinstance(raw, dict):
        raw = deep_merge(yaml.safe_load(Path(defaults).read_text(encoding="utf-8")) or {}, raw)
    errs = validate(raw)
    if errs:
        raise ConfigError(f"{p}: " + "; ".join(errs))
    syms = {n: SymbolSpec.from_config(n, d) for n, d in raw["symbols"].items()}
    return Config(raw=raw, version=config_hash(raw), path=str(p), symbols=syms)


def risk_units_check(cfg: Config) -> dict:
    """R3: ea.risk_percent (дзеркало InpRiskPercent, у %) має дорівнювати R_trade = daily_risk_pct / trades_per_day."""
    r_trade = cfg.raw["money"]["daily_risk_pct"] / cfg.raw["money"]["trades_per_day"]
    ea = float(cfg.raw["ea"]["risk_percent"])
    ok = abs(r_trade - ea) < 1e-9
    hint = ""
    if not ok and abs(r_trade - ea * 100) < 1e-9:
        hint = "ea.risk_percent виглядає як ЧАСТКА (0.0025) замість ВІДСОТКІВ (0.25) — різниця у 100×"
    elif not ok:
        hint = "ea.risk_percent ≠ R_trade — синхронізуйте з InpRiskPercent в EA"
    return {"r_trade_pct": r_trade, "ea_risk_percent": ea, "ok": ok, "hint": hint}
