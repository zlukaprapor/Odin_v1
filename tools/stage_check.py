"""python -m tools.stage_check S0 [--symbol EURUSD] [--days 3]
Код виходу: 0 — усе PASS; 1 — є FAIL; 3 — є PENDING/MANUAL/TODO без FAIL (етап ще не здано); 2 — помилка запуску."""
from __future__ import annotations

import argparse
import sys

from analytics.stagecheck import CHECKLISTS, run_stage, save_results
from core.config import load_config
from store.sqlite import Store
from tools.common import resolve_config, resolve_path

COL = {"PASS": "\033[32m", "FAIL": "\033[31m", "PENDING": "\033[33m", "MANUAL": "\033[36m", "TODO": "\033[90m"}
END = "\033[0m"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=list(CHECKLISTS))
    ap.add_argument("--symbol")
    ap.add_argument("--days", type=float, default=3)
    ap.add_argument("--config", default="base")
    ap.add_argument("--data-dir")
    ap.add_argument("--db")
    ap.add_argument("--no-save", action="store_true")
    ap.add_argument("--no-color", action="store_true")
    ap.add_argument("--verbose", "-v", action="store_true")
    a = ap.parse_args(argv)
    cfg = load_config(resolve_config(a.config))
    store = Store(resolve_path(a.db or cfg.get("paths.db")))
    syms = a.symbol.split(",") if a.symbol else list(cfg.symbols)
    res = run_stage(a.stage, cfg, resolve_path(a.data_dir or cfg.get("paths.data_dir")), store, syms, a.days)
    if not a.no_save:
        save_results(store, a.stage, res)
    color = not a.no_color and sys.stdout.isatty()
    print(f"stage_check {a.stage} · symbols={syms} · config {cfg.version}")
    w = max(len(r.name) for r in res)
    for r in res:
        st = f"{COL[r.status]}{r.status:<7}{END}" if color else f"{r.status:<7}"
        print(f"  {st} [{r.kind}] {r.name:<{w}}  {r.value}")
        if a.verbose and r.detail:
            for line in r.detail.splitlines():
                print(f"            {line}")
    sts = {r.status for r in res}
    if "FAIL" in sts:
        print("→ ЕТАП НЕ ЗДАНО: є FAIL"); return 1
    if sts != {"PASS"}:
        print("→ етап ще не здано: бракує живих даних / ручних відміток"); return 3
    print("→ усі перевірки PASS: можна натискати «Прийняти етап»"); return 0


if __name__ == "__main__":
    raise SystemExit(main())
