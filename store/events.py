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
    wants_levels = False                     # explain не накопичує історію змін рівнів

    def __init__(self):
        self.events: list[Event] = []
        self.traces: list[BarTrace] = []

    def level_updates(self, variant, symbol, rows, events):
        pass

    def emit(self, e: Event):
        self.events.append(e)

    def trace(self, t: BarTrace):
        self.traces.append(t)

    def flush(self):
        pass


_LV_SQL = ("INSERT INTO levels(variant,symbol,uid,layer,price,type,sigma,hits,created_bar,origin_bar,ended_bar,status,kind,tags,features_json) "
           "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(variant,symbol,uid) DO UPDATE SET price=excluded.price,"
           "type=excluded.type,sigma=excluded.sigma,hits=excluded.hits,ended_bar=excluded.ended_bar,status=excluded.status,"
           "tags=excluded.tags,features_json=excluded.features_json")
_LE_SQL = ("INSERT OR IGNORE INTO level_events(variant,symbol,level_uid,layer,bar_time,event,details_json) VALUES(?,?,?,?,?,?,?)")


class SqliteSink:
    wants_levels = True

    def __init__(self, store, batch: int = 2000):
        self.store, self.batch = store, batch
        self._ev: list[tuple] = []
        self._bt: list[tuple] = []
        self._lv: dict[tuple, tuple] = {}
        self._le: list[tuple] = []

    def level_updates(self, variant, symbol, rows, events):
        for r in rows:                                   # останній стан рівня в пачці перекриває попередні
            self._lv[(variant, symbol, r["uid"])] = (variant, symbol, r["uid"], r["layer"], r["price"], r["type"], r["sigma"],
                                                     r["hits"], r["created_bar"], r["origin_bar"], r["ended_bar"], r["status"],
                                                     r["kind"], _dumps(r["tags"]), _dumps(r["features"]))
        for uid, layer, bt, name, det in events:
            self._le.append((variant, symbol, uid, layer, bt, name, _dumps(det)))
        if len(self._lv) + len(self._le) >= self.batch * 5:
            self.flush()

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
        if self._lv:
            self.store.executemany(_LV_SQL, list(self._lv.values()))
            self._lv = {}
        if self._le:
            self.store.executemany(_LE_SQL, self._le)
            self._le = []
        if self._ev:
            self.store.executemany(f"INSERT INTO events({_EV_COLS}) VALUES({','.join('?' * 16)})", self._ev)
            self._ev = []
        if self._bt:
            self.store.executemany(f"INSERT OR REPLACE INTO bar_trace({_BT_COLS}) VALUES({','.join('?' * 12)})", self._bt)
            self._bt = []
        self.store.commit()


class JsonlSink:
    """logs/pipeline_{date}.jsonl; дата — за bar_time події (детерміновано для replay)."""
    wants_levels = False

    def level_updates(self, variant, symbol, rows, events):
        pass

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
        self.wants_levels = any(getattr(x, "wants_levels", False) for x in sinks)

    def level_updates(self, variant, symbol, rows, events):
        for x in self.sinks:
            if getattr(x, "wants_levels", False):
                x.level_updates(variant, symbol, rows, events)

    def emit(self, e):
        for s in self.sinks:
            s.emit(e)

    def trace(self, t):
        for s in self.sinks:
            s.trace(t)

    def flush(self):
        for s in self.sinks:
            s.flush()
