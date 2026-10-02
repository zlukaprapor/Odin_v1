"""Бар-бар'єр (ТЗ §2.1, R8): M15-бар обробляється, лише коли H1/D1 містять усі закриті бари до його закриття."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from data.feed import NS_TF, DataView


@dataclass
class BarrierResult:
    ok: bool
    missing: list[str] = field(default_factory=list)   # ТФ, яким бракує закритого бару
    warmup: list[str] = field(default_factory=list)    # ТФ, історія яких ще не почалась (початок файлу)
    detail: str = ""


def barrier_check(view: DataView, tfs=("H1", "D1")) -> BarrierResult:
    feed, tc = view.feed, view.tc_ns
    missing, warmup, notes = [], [], []
    for tf in tfs:
        arr = feed.ns[tf]
        step = NS_TF[tf]
        expected = (tc // step) * step - step           # відкриття останнього бару, що мав би бути закритий
        if len(arr) == 0 or expected < arr[0]:
            warmup.append(tf)
            continue
        n = view.n_h1 if tf == "H1" else view.n_d1
        last = arr[n - 1] if n else -1
        if last >= expected:
            continue
        # бара немає: можливо, ринок був закритий у цьому періоді (вихідні) — тоді M15-барів там теж немає
        m15 = feed.ns["M15"]
        lo = int(np.searchsorted(m15, expected, side="left"))
        hi = int(np.searchsorted(m15, expected + step, side="left"))
        if min(hi, view.i + 1) - lo > 0:
            missing.append(tf)
            notes.append(f"{tf}: очікувався бар {np.datetime64(int(expected), 'ns')}, останній у файлі "
                         f"{np.datetime64(int(last), 'ns') if n else '—'}")
    return BarrierResult(ok=not missing, missing=missing, warmup=warmup, detail="; ".join(notes))
