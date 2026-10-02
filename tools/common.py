from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def resolve_config(name_or_path: str | None) -> Path:
    """'base'/None → config/settings.yaml; 'name' → config/variants/name.yaml (якщо є); інакше — шлях."""
    if not name_or_path or name_or_path == "base":
        return ROOT / "config" / "settings.yaml"
    v = ROOT / "config" / "variants" / f"{name_or_path}.yaml"
    return v if v.exists() else Path(name_or_path)


def resolve_path(p: str, cfg_dir: Path | None = None) -> Path:
    q = Path(p)
    return q if q.is_absolute() else (ROOT / q)
