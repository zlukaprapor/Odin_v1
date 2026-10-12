"""python -m tools.replay_cli --symbol EURUSD --from 2020-01-01 --to 2024-12-31 --config base"""
from __future__ import annotations

import argparse
import sys

from core.config import load_config
from data.validator import DataValidationError
from data.loader import DataError
from pipeline.replay import run_replay
from store.sqlite import Store
from tools.common import resolve_config, resolve_path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Replay історії бар-за-баром (той самий Pipeline, що й live)")
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--from", dest="date_from")
    ap.add_argument("--to", dest="date_to")
    ap.add_argument("--config", default="base")
    ap.add_argument("--data-dir")
    ap.add_argument("--db")
    ap.add_argument("--variant", default="base")
    ap.add_argument("--stages", help="напр. S0,S1 (за замовч. — з конфіга)")
    ap.add_argument("--trace-level", choices=["funnel", "setups", "full"], default=None)
    ap.add_argument("--no-jsonl", action="store_true")
    ap.add_argument("--no-validate", action="store_true")
    ap.add_argument("--profile", action="store_true", help="показати, на що йде час (для оптимізації)")
    a = ap.parse_args(argv)
    cfg = load_config(resolve_config(a.config))
    data_dir = resolve_path(a.data_dir or cfg.get("paths.data_dir"))
    store = Store(resolve_path(a.db or cfg.get("paths.db")))
    stages = a.stages.split(",") if a.stages else None
    import cProfile, pstats
    prof = cProfile.Profile() if a.profile else None
    try:
        if prof:
            prof.enable()
        st = run_replay(cfg, a.symbol, data_dir, store, a.date_from, a.date_to, a.variant, stages,
                        a.trace_level or "setups", None if a.no_jsonl else resolve_path(cfg.get("paths.logs_dir")),
                        validate=not a.no_validate)
    except (DataValidationError, DataError) as e:
        print(f"ЗУПИНКА (дані): {e}", file=sys.stderr)
        return 2
    finally:
        if prof:
            prof.disable()
    print(f"{st.symbol}: {st.bars} барів, помилок даних: {st.errors}, {st.elapsed_sec:.1f}с "
          f"({st.bars / max(st.elapsed_sec, 1e-9):.0f} бар/с); неділь злито: {st.d1_sunday_merges}; config {cfg.version}")
    for w in st.warnings:
        print("  ⚠", w)
    if prof:
        print("\n=== ПРОФІЛЬ (скопіюйте все нижче) ===")
        pstats.Stats(prof).sort_stats("cumulative").print_stats(28)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
