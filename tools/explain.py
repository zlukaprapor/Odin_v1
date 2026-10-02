"""python -m tools.explain EURUSD 2026.09.17T17:15 [--variant base]
Перераховує один бар у trace_level=full (детерміновано, P4) і друкує ланцюжок «чому наказ виник/не виник»."""
from __future__ import annotations

import argparse
import sys

from core.config import ALL_STAGES, load_config
from core.timeutil import format_bar_time, parse_bar_time
from pipeline.pipeline import IMPLEMENTED_STAGES, STAGE_TITLES, FUNNEL_KEYS, Pipeline, effective_stages
from pipeline.replay import build_feed
from store.events import MemorySink
from tools.common import resolve_config, resolve_path

GREEN, YELLOW, RED, GREY, END = "\033[32m", "\033[33m", "\033[31m", "\033[90m", "\033[0m"
MARK = {"ok": ("✔", GREEN), "rejected": ("✘", YELLOW), "error": ("‼", RED), "info": ("•", GREY)}


def explain(cfg, symbol: str, bar_time: str, data_dir, variant="base", color=True, stages=None) -> str:
    feed, _, _ = build_feed(cfg, symbol, data_dir, validate=False)
    sink = MemorySink()
    stages = stages or effective_stages(cfg)
    pipe = Pipeline(cfg, sink, mode="explain", variant=variant, trace_level="full", stages=stages)
    t = parse_bar_time(bar_time)
    res = pipe.process_bar(symbol, feed, t)
    c = (lambda s, col: f"{col}{s}{END}") if color else (lambda s, col: s)
    out = [f"EXPLAIN {symbol} M15 {format_bar_time(t)}  config={cfg.version}  stages_enabled={stages}  trace_level=full"]
    by_stage = {r.stage: r for r in res.results}
    for st in ALL_STAGES:
        title = STAGE_TITLES[st]
        r = by_stage.get(st)
        if r is None:
            why = "не реалізовано" if st not in IMPLEMENTED_STAGES else ("не увімкнено" if st not in stages else "пропущено (воронка обірвана вище)")
            out.append(c(f"  {st} {title:<8} —  {why}", GREY))
            continue
        mk, col = MARK[r.result]
        head = f"  {st} {title:<8} {c(mk + ' ' + r.result, col)}"
        if r.reason_code:
            head += f"  {r.reason_code}: {r.reason}"
        out.append(head)
        for ch in r.checks:
            m, cc = ("✔", GREEN) if ch.get("passed") else ("✘", RED)
            out.append(f"       {c(m, cc)} {ch['name']}: {ch.get('value')}   [поріг: {ch.get('threshold')}]")
        if r.inputs:
            out.append(f"       входи: {r.inputs}")
    out.append("  воронка: " + " → ".join(f"{k} {res.funnel[k]}" for k in FUNNEL_KEYS))
    out.append(f"  htf_stale={res.htf_stale}  order_allowed={res.order_allowed}")
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("symbol")
    ap.add_argument("bar_time", help="час ВІДКРИТТЯ M15-бару, напр. 2026.09.17T17:15")
    ap.add_argument("--variant", default="base")
    ap.add_argument("--config", default="base")
    ap.add_argument("--data-dir")
    ap.add_argument("--stages")
    ap.add_argument("--no-color", action="store_true")
    a = ap.parse_args(argv)
    cfg = load_config(resolve_config(a.config))
    try:
        print(explain(cfg, a.symbol, a.bar_time, resolve_path(a.data_dir or cfg.get("paths.data_dir")), a.variant,
                      not a.no_color, a.stages.split(",") if a.stages else None))
    except KeyError as e:
        print(f"ПОМИЛКА: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
