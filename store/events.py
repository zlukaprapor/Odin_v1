"""Модель подій (ТЗ §4.1): SQLite (events, bar_trace) + JSONL для людини. Приймачі (sinks) взаємозамінні."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from core.reasons import is_valid


@dataclass
class Event:
    ts: str
    variant: str
    mode: str
    symbol: str
    tf: str
    bar_time: str
    trace_id: str
    stage: str
    module: str
    result: str                    # ok | rejected | error | info
    config_version: str
    reason_code: str | None = None
    reason: str = ""
    setup_id: str | None = None
    inputs: dict = field(default_factory=dict)
    checks: list = field(default_factory=list)

    def __post_init__(self):
        assert is_valid(self.reason_code), f"невідомий reason_code {self.reason_code!r} (core/reasons.py)"


@dataclass
class BarTrace:
    variant: str
    mode: str
    symbol: str
    tf: str
    bar_time: str
    trace_id: str
    config_version: str
    funnel: dict
    last_module: str
    last_result: str
    last_reason_code: str | None
    meta: dict = field(default_factory=dict)


_EV_COLS = ("ts,variant,mode,symbol,tf,bar_time,trace_id,setup_id,stage,module,result,reason_code,reason,"
            "config_version,inputs_json,checks_json")
_BT_COLS = ("variant,mode,symbol,tf,bar_time,trace_id,config_version,funnel_json,last_module,last_result,"
            "last_reason_code,meta_json")


def _dumps(x) -> str:
    return json.dumps(x, ensure_ascii=False, sort_keys=True, default=str)


class MemorySink:
    def __init__(self):
        self.events: list[Event] = []
        self.traces: list[BarTrace] = []

    def emit(self, e: Event):
        self.events.append(e)

    def trace(self, t: BarTrace):
        self.traces.append(t)

    def flush(self):
        pass


class SqliteSink:
    def __init__(self, store, batch: int = 2000):
        self.store, self.batch = store, batch
        self._ev: list[tuple] = []
        self._bt: list[tuple] = []

    def emit(self, e: Event):
        self._ev.append((e.ts, e.variant, e.mode, e.symbol, e.tf, e.bar_time, e.trace_id, e.setup_id, e.stage,
                         e.module, e.result, e.reason_code, e.reason, e.config_version, _dumps(e.inputs), _dumps(e.checks)))
        if len(self._ev) >= self.batch:
            self.flush()

    def trace(self, t: BarTrace):
        self._bt.append((t.variant, t.mode, t.symbol, t.tf, t.bar_time, t.trace_id, t.config_version,
                         _dumps(t.funnel), t.last_module, t.last_result, t.last_reason_code, _dumps(t.meta)))
        if len(self._bt) >= self.batch:
            self.flush()

    def flush(self):
        if self._ev:
            self.store.executemany(f"INSERT INTO events({_EV_COLS}) VALUES({','.join('?' * 16)})", self._ev)
            self._ev = []
        if self._bt:
            self.store.executemany(f"INSERT OR REPLACE INTO bar_trace({_BT_COLS}) VALUES({','.join('?' * 12)})", self._bt)
            self._bt = []
        self.store.commit()


class JsonlSink:
    """logs/pipeline_{date}.jsonl; дата — за bar_time події (детерміновано для replay)."""

    def __init__(self, logs_dir: str | Path):
        self.dir = Path(logs_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._fh: dict[str, object] = {}

    def emit(self, e: Event):
        day = e.bar_time[:10].replace(".", "-")
        fh = self._fh.get(day)
        if fh is None:
            fh = self._fh[day] = open(self.dir / f"pipeline_{day}.jsonl", "a", encoding="utf-8")
        fh.write(_dumps(asdict(e)) + "\n")

    def trace(self, t: BarTrace):
        pass

    def flush(self):
        for fh in self._fh.values():
            fh.flush()


class MultiSink:
    def __init__(self, *sinks):
        self.sinks = sinks

    def emit(self, e):
        for s in self.sinks:
            s.emit(e)

    def trace(self, t):
        for s in self.sinks:
            s.trace(t)

    def flush(self):
        for s in self.sinks:
            s.flush()
