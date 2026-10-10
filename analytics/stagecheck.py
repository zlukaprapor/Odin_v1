"""Live-перевірки етапів (ТЗ §7.0). A — автоматично (цей модуль), M — власник у вкладці етапу.
Статуси: PASS | FAIL | PENDING (бракує живих даних) | MANUAL (чекає ручної відмітки) | TODO (етап не реалізовано)."""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np

from core.config import ALL_STAGES, Config
from data.loader import DataError
from data.validator import validate_symbol
from pipeline.pipeline import IMPLEMENTED_STAGES, Pipeline
from pipeline.replay import build_feed
from store.events import MemorySink

# --- повний перелік з §7.0: (id, назва, тип, критерій) ---
CHECKLISTS: dict[str, list[tuple]] = {
    "S0": [("s0.fresh", "Свіжість CSV", "A", "після закриття бару файл оновлено вчасно (mtime) у 90% випадків: M15 ≤ 8 с, H1 ≤ 10 с, D1 ≤ 30 с; розриви ринку/збої (> +60 с) рахуються окремо; потрібно ≥20 вимірів M15, ≥5 H1, ≥2 D1"),
           ("s0.time", "Серверний час", "A", "усі D1-бари мають 00:00 (офсет EA = 0)"),
           ("s0.d1x", "D1 з EA ↔ агрегація H1", "A", "OHLC збігаються ≥ 99.5% днів; розбіжності перелічено"),
           ("s0.d1w", "D1 на тиждень", "A", "не більше 5 (неділя злита); жодного дня з H1-даними без D1; короткі святкові тижні — норма"),
           ("s0.valid", "digits/OHLC/монотонність", "A", "0 порушень"),
           ("s0.barrier", "Бар-бар'єр", "A", "20 живих M15-барів поспіль без DATA_LAG"),
           ("s0.restart", "Рестарт", "A", "після перезапуску bar_trace останніх 10 барів ідентичний")],
    "S1": [("s1.future", "Рівні лише на закритті бару", "A", "3 доби: жодної level_events з bar_time у майбутньому"),
           ("s1.batch", "Батч ↔ інкремент", "A", "levels_asof(t) = інкрементальному стану на останніх 200 барах"),
           ("s1.eps", "Графік «рівні vs ε»", "M", "є плато; обрано eps_*"),
           ("s1.labels", "Розмітка ≥ 50 рівнів/символ", "M", "precision/recall виміряно; фіксується базова лінія"),
           ("s1.eye", "Огляд очима", "M", "рівні на живому графіку збігаються з тим, що ви намалювали б самі (рис. 2.22–2.29)")],
    "S2": [("s2.atr", "ATR_D", "M", "ручний калькулятор у вкладці збігається з системою на 5 днях"),
           ("s2.fit", "Придатність", "A", "частка днів ATR ≥ 5·δ_SL по символу; зафіксовано рішення по sl_mode"),
           ("s2.gas", "Gas-tank", "M", "на ≥ 2 днях gas_left рухається з ціною і враховує гап")],
    "S3": [("s3.funnel", "Воронка повна", "A", "сума ланок = кількість барів; немає барів без bar_trace"),
           ("s3.eye", "Патерн очима", "M", "≥ 10 кандидатів переглянуто: «БСУ–БПУ1–БПУ2 справді є»"),
           ("s3.replay", "Replay = live", "A", "replay тієї ж доби дає ті самі сетапи/ордери"),
           ("s3.fillsim", "Fillsim", "M", "≥ 10 заявок звірено з графіком/тестером MT5")],
    "S4": [("s4.paper", "Paper без падінь", "A", "≥ 5 діб, ≥ 2 shadow-варіанти"),
           ("s4.reload", "Hot-reload", "A", "зміна конфіга діє з наступного бару"),
           ("s4.restart", "Рестарт посеред дня", "A", "результат ідентичний (P4)")],
    "S5": [("s5.limits", "Ліміти", "A", "синтетичний день: 3 збитки → стоп, скидання на новій добі"),
           ("s5.units", "Одиниці ризику", "A", "ea.risk_percent ↔ R_trade коректно (0.25 vs 0.0025)")],
    "S6": [("s6.dry", "EA DryRun", "M", "EA приймає файл, у журналі коректні entry/SL/TP/лот"),
           ("s6.pending", "Відкладений ордер на demo", "M", "limit на правильній ціні, SL/TP, valid_until"),
           ("s6.status", "Статус", "A", "_status.json містить open_price, last_close.r, pending[]"),
           ("s6.ack", "Слідж/ack", "A", "звіт по ≥ 10 заявках; PRESUMED_REJECTED = 0"),
           ("s6.kill", "Kill-switch", "M", "скасовує pending і блокує нові за ≤ 1 цикл EA")],
    "S7": [("s7.each", "Кожен новий патерн", "M", "окремий shadow-варіант, воронка, ≥ 10 кандидатів переглянуто")],
    "S8": [("s8.sweep", "Перебір", "A", "к-сть комбінацій і OOS-метрика у звіті")],
}


@dataclass
class CheckResult:
    check_id: str
    name: str
    kind: str
    status: str
    value: str = ""
    threshold: str = ""
    detail: str = ""


def _worst(statuses: list[str]) -> str:
    for s in ("FAIL", "PENDING", "MANUAL", "TODO"):
        if s in statuses:
            return s
    return "PASS"


def _meta(stage, cid):
    return next((c for c in CHECKLISTS[stage] if c[0] == cid))


# ---------------- реалізації S0 ----------------
MIN_OBS = {"M15": 20, "H1": 5, "D1": 2}      # мінімум вимірів, щоб робити висновок (H1 — раз на годину, D1 — раз на добу)
FRESH_QUANTILE = 0.90                          # частка оновлень, що мають вкластися в ліміт
LIMIT_DEFAULT = {"M15": 8.0, "H1": 10.0, "D1": 30.0}   # EA переписує повні файли історії послідовно M15→H1→D1
GAP_SEC = 60.0                                 # відставання від типового понад це = розрив ринку/збій, а не затримка запису
GAP_SHARE_MAX = 0.25


def freshness_limit(cfg: Config, tf: str) -> float:
    """Ліміт свіжості для ТФ. Перевизначається в конфігу: data.freshness_max_sec_by_tf: {M15: 5, H1: 10, D1: 30}."""
    return float((cfg.get("data.freshness_max_sec_by_tf", {}) or {}).get(tf, LIMIT_DEFAULT[tf]))


def _fresh(cfg: Config, store, symbols, days: float) -> CheckResult:
    _, name, kind, crit = _meta("S0", "s0.fresh")
    per, st = [], []
    for sym in symbols:
        for tf in ("M15", "H1", "D1"):
            lim = freshness_limit(cfg, tf)
            rows = store.query("SELECT delta_sec FROM file_obs WHERE symbol=? AND tf=? ORDER BY id DESC LIMIT 300", (sym, tf))
            if len(rows) < MIN_OBS[tf]:
                per.append(f"{sym} {tf}: {len(rows)} з {MIN_OBS[tf]} потрібних вимірів — чекаємо"); st.append("PENDING"); continue
            d = np.array([r[0] for r in rows])
            k = round(float(np.median(d)) / 900.0) * 900.0     # різниця поясів комп'ютера й сервера (кратна 15 хв)
            lag = d - k
            normal = lag[lag <= float(np.median(lag)) + GAP_SEC]
            gaps = len(lag) - len(normal)
            p90 = float(np.quantile(normal, FRESH_QUANTILE))
            bad_gaps = gaps / len(lag) > GAP_SHARE_MAX
            per.append(f"{sym} {tf}: {FRESH_QUANTILE:.0%} оновлень ≤ {p90:.1f}с (ліміт {lim:.0f}с), медіана {float(np.median(normal)):.1f}с, "
                       f"розривів/збоїв (> +{GAP_SEC:.0f}с, не враховано): {gaps} з {len(lag)}, зсув годинників {k / 3600:+.2f}г")
            st.append("FAIL" if (p90 > lim or bad_gaps) else "PASS")
    return CheckResult("s0.fresh", name, kind, _worst(st), value="; ".join(per[:3]),
                       threshold=f"{FRESH_QUANTILE:.0%} оновлень у межах: M15 {freshness_limit(cfg,'M15'):.0f} с, H1 {freshness_limit(cfg,'H1'):.0f} с, D1 {freshness_limit(cfg,'D1'):.0f} с",
                       detail="\n".join(per))


def _validation_checks(cfg: Config, data_dir, symbols) -> list[CheckResult]:
    out = {k: ([], []) for k in ("s0.time", "s0.d1x", "s0.d1w", "s0.valid")}
    for sym in symbols:
        try:
            rep = validate_symbol(data_dir, sym, cfg.symbols[sym], cfg.get("data.d1_match_min_ratio", 0.995),
                                  cfg.get("data.max_gap_bars", 4))
        except DataError as e:
            for k in out:
                out[k][0].append("FAIL"); out[k][1].append(f"{sym}: {e}")
            continue
        d1 = rep["D1"]
        nm = [i for i in d1.issues if i.code == "D1_NOT_MIDNIGHT"]
        out["s0.time"][0].append("FAIL" if nm else "PASS")
        out["s0.time"][1].append(f"{sym}: " + (f"{nm[0].count} D1-барів не о 00:00 (напр. {nm[0].examples[:2]})" if nm else "усі D1 о 00:00"))
        x = rep["D1x"]
        ratio = x.stats["match_ratio"]
        out["s0.d1x"][0].append("PASS" if x.ok else "FAIL")
        out["s0.d1x"][1].append(f"{sym}: збіг {ratio:.2%}, розбіжних днів {x.stats['mismatch_days']}")
        w = d1.stats
        bad = [i for i in d1.issues if i.level == "error" and i.code in ("D1_WEEK_COUNT", "D1_MISSING")]
        short = sum(i.count for i in d1.issues if i.code == "D1_SHORT_WEEKS")
        out["s0.d1w"][0].append("FAIL" if bad else "PASS")
        txt = "; ".join(f"{i.code}×{i.count} (напр. {', '.join(i.examples[:2])})" for i in bad)
        out["s0.d1w"][1].append(f"{sym}: розподіл {w.get('d1_per_week')} · " +
                                (txt if bad else f"пропущених днів 0, тижнів >5 барів 0; коротких (свята) тижнів: {short} — норма"))
        errs = [i for r in rep.values() for i in r.issues if i.level == "error" and i.code in
                ("OHLC_INVALID", "TIME_DUPLICATE", "TIME_NOT_MONOTONIC", "PRICE_DIGITS")]
        out["s0.valid"][0].append("FAIL" if errs else "PASS")
        out["s0.valid"][1].append(f"{sym}: " + ("; ".join(f"{i.code}×{i.count}" for i in errs) if errs else "0 порушень"))
    res = []
    for cid, (st, det) in out.items():
        _, name, kind, crit = _meta("S0", cid)
        res.append(CheckResult(cid, name, kind, _worst(st), value=det[0] if det else "", threshold=crit, detail="\n".join(det)))
    return res


def _barrier(cfg, store, symbols) -> CheckResult:
    _, name, kind, crit = _meta("S0", "s0.barrier")
    st, det = [], []
    for sym in symbols:
        rows = store.query("SELECT last_reason_code, meta_json FROM bar_trace WHERE symbol=? AND mode IN ('paper','live') "
                           "ORDER BY bar_time DESC LIMIT 20", (sym,))
        if len(rows) < 20:
            st.append("PENDING"); det.append(f"{sym}: {len(rows)}/20 живих барів"); continue
        lag = sum(1 for r in rows if r[0] == "DATA_LAG" or json.loads(r[1] or "{}").get("htf_stale"))
        st.append("FAIL" if lag else "PASS"); det.append(f"{sym}: DATA_LAG у {lag} з 20")
    return CheckResult("s0.barrier", name, kind, _worst(st), value=det[0] if det else "", threshold=crit, detail="\n".join(det))


def _restart(cfg: Config, store, data_dir, symbols) -> CheckResult:
    _, name, kind, crit = _meta("S0", "s0.restart")
    st, det = [], []
    for sym in symbols:
        rows = store.query("SELECT * FROM bar_trace WHERE symbol=? ORDER BY CASE mode WHEN 'live' THEN 0 WHEN 'paper' THEN 1 ELSE 2 END, "
                           "bar_time DESC LIMIT 400", (sym,))
        if not rows:
            st.append("PENDING"); det.append(f"{sym}: немає bar_trace"); continue
        mode = rows[0]["mode"]
        rows = [r for r in rows if r["mode"] == mode][:10]
        rows = [r for r in rows if not json.loads(r["meta_json"] or "{}").get("htf_stale")]
        try:
            feed, _, _ = build_feed(cfg, sym, data_dir, validate=False)
        except DataError as e:
            st.append("FAIL"); det.append(f"{sym}: {e}"); continue
        sink = MemorySink()
        pipe = Pipeline(cfg, sink, mode=mode, variant=rows[0]["variant"], trace_level="setups")
        bad = 0
        for r in rows:
            sink.traces.clear()
            try:
                pipe.process_bar(sym, feed, _pt(r["bar_time"]))
            except KeyError:
                bad += 1; continue
            t = sink.traces[-1]
            same = (json.dumps(t.funnel, sort_keys=True, ensure_ascii=False, default=str) == r["funnel_json"]
                    and t.last_module == r["last_module"] and t.last_result == r["last_result"]
                    and t.last_reason_code == r["last_reason_code"])
            bad += not same
        st.append("FAIL" if bad else "PASS"); det.append(f"{sym}: {len(rows) - bad}/{len(rows)} барів ідентичні перерахунку (mode={mode})")
    return CheckResult("s0.restart", name, kind, _worst(st), value=det[0] if det else "", threshold=crit, detail="\n".join(det))


def _pt(s):
    from core.timeutil import parse_bar_time
    return parse_bar_time(s)


def _s1_checks(cfg: Config, store, data_dir, symbols) -> dict:
    from levels.params import LevelParams
    from levels.verify import batch_vs_incremental, future_events, sliced_feed
    res = {}
    fut_st, fut_det, bat_st, bat_det = [], [], [], []
    for sym in symbols:
        try:
            feed, _, _ = build_feed(cfg, sym, data_dir, validate=False)
        except DataError as e:
            fut_st.append("FAIL"); bat_st.append("FAIL"); fut_det.append(f"{sym}: {e}"); bat_det.append(f"{sym}: {e}")
            continue
        bad = future_events(store, sym, feed)
        days = store.query("SELECT COUNT(DISTINCT substr(bar_time,1,10)) FROM bar_trace WHERE symbol=? AND mode IN ('paper','live') "
                           "AND last_module LIKE 'S1.%'", (sym,))[0][0]
        if bad:
            fut_st.append("FAIL"); fut_det += bad
        elif days < 3:
            fut_st.append("PENDING"); fut_det.append(f"{sym}: живих діб із S1: {days} з 3 (подій з майбутнього немає)")
        else:
            fut_st.append("PASS"); fut_det.append(f"{sym}: {days} діб, подій з майбутнього 0")
        P = LevelParams.from_config(cfg, sym)
        ok, det = batch_vs_incremental(sliced_feed(feed), P)
        bat_st.append("PASS" if ok else "FAIL"); bat_det.append(f"{sym}: {det}")
    for cid, st, det in (("s1.future", fut_st, fut_det), ("s1.batch", bat_st, bat_det)):
        _, name, kind, crit = _meta("S1", cid)
        res[cid] = CheckResult(cid, name, kind, _worst(st), det[0] if det else "", crit, "\n".join(det))
    return res


def run_stage(stage: str, cfg: Config, data_dir, store, symbols=None, days: float = 3) -> list[CheckResult]:
    symbols = symbols or list(cfg.symbols)
    if stage not in IMPLEMENTED_STAGES:
        return [CheckResult(c[0], c[1], c[2], "TODO", "", c[3], "етап ще не реалізовано") for c in CHECKLISTS[stage]]
    results: dict[str, CheckResult] = {}
    if stage == "S0":
        results["s0.fresh"] = _fresh(cfg, store, symbols, days)
        for r in _validation_checks(cfg, data_dir, symbols):
            results[r.check_id] = r
        results["s0.barrier"] = _barrier(cfg, store, symbols)
        results["s0.restart"] = _restart(cfg, store, data_dir, symbols)
    if stage == "S1":
        results.update(_s1_checks(cfg, store, data_dir, symbols))
    out = []
    for cid, name, kind, crit in CHECKLISTS[stage]:
        r = results.get(cid)
        if r is None:                      # ручна перевірка → беремо відмітку власника
            row = store.query("SELECT status, note FROM stage_checks WHERE stage=? AND check_id=?", (stage, cid))
            val = ""
            if cid == "s1.labels":
                cnt = {x[0]: x[1] for x in store.query("SELECT symbol, COUNT(*) FROM labels WHERE target_type='level' AND label IN ('true','false') GROUP BY symbol")}
                val = ", ".join(f"{s_}: {cnt.get(s_, 0)}" for s_ in symbols) + " розмічених рівнів (потрібно ≥ 50 на символ)"
            r = CheckResult(cid, name, kind, (row[0][0] if row else "MANUAL"), val, crit, row[0][1] if row else "")
        out.append(r)
    return out


def save_results(store, stage: str, results: list[CheckResult]):
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    store.executemany("INSERT INTO stage_check_results VALUES(?,?,?,?,?,?,?,?,?)",
                      [(ts, stage, r.check_id, r.name, r.kind, r.status, r.value, r.threshold, r.detail) for r in results])
    store.commit()


def latest_results(store, stage: str) -> list[dict]:
    rows = store.query("SELECT * FROM stage_check_results WHERE stage=? AND run_ts=(SELECT MAX(run_ts) FROM stage_check_results WHERE stage=?)",
                       (stage, stage))
    return [dict(r) for r in rows]


def can_accept(results: list[CheckResult]) -> bool:
    return all(r.status == "PASS" for r in results)


def _commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=3).stdout.strip() or "n/a"
    except Exception:
        return "n/a"


def accept_stage(store, cfg: Config, stage: str, results: list[CheckResult]) -> bool:
    """«Прийняти етап»: лише коли всі перевірки PASS. Вмикає наступний етап (runtime_flags.accepted_next)."""
    if not can_accept(results):
        return False
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    store.execute("INSERT OR REPLACE INTO stage_acceptance VALUES(?,?,?,?)", (stage, ts, cfg.version, _commit()))
    i = ALL_STAGES.index(stage)
    if i + 1 < len(ALL_STAGES):
        cur = store.query("SELECT value FROM runtime_flags WHERE key='accepted_next'")
        lst = json.loads(cur[0][0]) if cur else []
        nxt = ALL_STAGES[i + 1]
        if nxt not in lst:
            lst.append(nxt)
        store.execute("INSERT OR REPLACE INTO runtime_flags VALUES('accepted_next', ?, ?)", (json.dumps(lst), ts))
    store.commit()
    return True
