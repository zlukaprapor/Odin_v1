"""Живий цикл S0: стежить за файлами EA, пише file_obs та bar_trace (mode=paper). Ордерів не пише (S0).
  python -m tools.s0_live [--symbols EURUSD,GBPJPY] [--once]"""
from __future__ import annotations

import argparse
import time

from core.config import load_config
from data.watcher import S0Live
from pipeline.replay import register_config
from store.sqlite import Store
from tools.common import resolve_config, resolve_path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols")
    ap.add_argument("--config", default="base")
    ap.add_argument("--data-dir")
    ap.add_argument("--db")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--interval", type=float, default=1.0)
    a = ap.parse_args(argv)
    cfg = load_config(resolve_config(a.config))
    store = Store(resolve_path(a.db or cfg.get("paths.db")))
    register_config(store, cfg)
    live = S0Live(cfg, resolve_path(a.data_dir or cfg.get("paths.data_dir")), store,
                  a.symbols.split(",") if a.symbols else list(cfg.symbols))
    print(f"S0 live: {live.symbols} · config {cfg.version} · Ctrl+C для виходу")
    try:
        while True:
            n = live.step()
            if n:
                print(f"оброблено барів: {n}", flush=True)
            if a.once:
                return 0
            time.sleep(a.interval)
    except KeyboardInterrupt:
        print("\nзупинено (Ctrl+C). Накопичені бари збережено; наступний запуск продовжить з того ж місця.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
