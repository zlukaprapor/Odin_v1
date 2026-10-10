"""Вкладка S1 «Рівні»: Графік з рівнями · Level Lab (пісочниця ε/ваги, «рівні vs ε») · Таблиця й розмітка (precision/recall)."""
from __future__ import annotations

import json
import os

import pandas as pd
import streamlit as st

from core.timeutil import TF_SECONDS
from dashboard import db
from data.loader import csv_path, read_csv
from store.sqlite import Store

COLORS = {"trend_break": "#d62728", "mirror": "#9467bd", "historical": "#8c564b", "fb_formed": "#ff7f0e", "limit": "#1f77b4",
          "consolidation": "#17becf", "paranormal": "#bcbd22", "gap": "#7f7f7f", "keypoint": "#c7c7c7"}


@st.cache_data(show_spinner=False)
def _candles(path: str, mtime: float) -> pd.DataFrame:
    return read_csv(path, retries=1, debounce_ms=0)


def _tf_off(layer: str) -> pd.Timedelta:
    return pd.Timedelta(seconds=TF_SECONDS[layer])


# ---------------------------------------------------------------- Графік
def _chart(ctx):
    cfg = ctx["cfg"]
    c1, c2, c3, c4 = st.columns(4)
    sym = c1.selectbox("Символ", list(cfg.symbols), key="s1c_sym")
    tf = c2.selectbox("Свічки", ["H1", "D1", "M15"], key="s1c_tf")
    nbars = c3.slider("Барів", 50, 1500, 300, key="s1c_n")
    min_sig = c4.slider("Мін. σ (відсікає слабкі)", 0.0, 40.0, 3.0, 0.5, key="s1c_sig")
    layers = st.multiselect("Шари рівнів", ["D1", "H1"], ["D1", "H1"], key="s1c_layers")
    show_broken = st.checkbox("Показувати пробиті/плаваючі", False, key="s1c_broken")
    p = csv_path(ctx["data_dir"], sym, tf)
    if not p.exists():
        st.info(f"Немає {p.name} у теці даних."); return
    try:
        import plotly.graph_objects as go
    except ImportError:
        st.error("Потрібен plotly:  pip install plotly"); return
    df = _candles(str(p), os.stat(p).st_mtime).iloc[-nbars:]
    start, end = df.index[0], df.index[-1] + _tf_off(tf)
    lv = db.q(ctx["db"], "SELECT uid, layer, price, type, sigma, hits, created_bar, ended_bar, status, tags, features_json FROM levels "
                         "WHERE variant='base' AND symbol=? AND sigma>=?", (sym, min_sig))
    if lv.empty:
        st.info("Для цього символу в БД ще немає рівнів. Натисніть кнопку нижче або запустіть: "
                f"python main.py replay --symbol {sym} --stages S0,S1")
        if st.button("Порахувати рівні зараз (replay S0+S1, повна історія)", key="s1c_run"):
            from pipeline.replay import run_replay
            s = Store(ctx["db"])
            with st.spinner("Рахую рівні…"):
                r = run_replay(cfg, sym, ctx["data_dir"], s, stages=["S0", "S1"], trace_level="setups")
            s.close()
            st.success(f"Готово: {r.bars} барів за {r.elapsed_sec:.0f} с. Оновіть сторінку (R).")
        return
    lv = lv[lv["layer"].isin(layers)]
    if not show_broken:
        lv = lv[lv["status"] == "active"] if False else lv[lv["status"].isin(["active", "archived"])]
    lv = lv.assign(x0=[pd.to_datetime(c, format="%Y.%m.%dT%H:%M") + _tf_off(l) for c, l in zip(lv["created_bar"], lv["layer"])],
                   x1=[pd.to_datetime(e, format="%Y.%m.%dT%H:%M") if isinstance(e, str) else None for e in lv["ended_bar"]])
    lv = lv[(lv["x0"] <= end) & (lv["x1"].isna() | (lv["x1"] >= start))]
    lv = lv.sort_values("sigma", ascending=False).head(80)
    fig = go.Figure(go.Candlestick(x=df.index, open=df["open"], high=df["high"], low=df["low"], close=df["close"],
                                   name=f"{sym} {tf}", increasing_line_color="#26a69a", decreasing_line_color="#ef5350"))
    hx, hy, ht = [], [], []
    for r in lv.itertuples():
        xa, xb = max(r.x0, start), (r.x1 if pd.notna(r.x1) else end)
        w = 1 + min(r.sigma / 6.0, 4)
        fig.add_shape(type="line", x0=xa, x1=xb, y0=r.price, y1=r.price,
                      line=dict(color=COLORS.get(r.type, "#999"), width=w, dash="solid" if r.layer == "D1" else "dot"))
        f = json.loads(r.features_json or "{}")
        parts = "<br>".join(f"{k}: {v:.2f}" for k, v in f.get("sigma_parts", {}).items() if v)
        hx.append(xb); hy.append(r.price)
        ht.append(f"<b>{r.layer} {r.type}</b> σ={r.sigma:.1f}<br>удари {r.hits}, стан {r.status}<br>{parts}")
    fig.add_trace(go.Scatter(x=hx, y=hy, mode="markers", marker=dict(size=9, opacity=0.01), hovertext=ht, hoverinfo="text", showlegend=False))
    fig.update_layout(height=620, xaxis_rangeslider_visible=False, margin=dict(l=10, r=10, t=30, b=10))
    st.plotly_chart(fig, use_container_width=True)
    leg = " · ".join(f"<span style='color:{c}'>■</span> {t}" for t, c in COLORS.items())
    st.markdown(leg + "  ·  суцільна лінія = D1, крапкова = H1, товщина = σ", unsafe_allow_html=True)
    st.caption("Рівень малюється з моменту, коли він став ВІДОМИМ (закриття бару підтвердження), а не з моменту екстремуму — без заднього числа.")


# ---------------------------------------------------------------- Level Lab
@st.cache_data(show_spinner=False)
def _lab_build(_cfg, cfg_version: str, data_dir: str, symbol: str, overrides_json: str, use_h1: bool, years: float, mt: tuple):
    from levels.book import LevelBook
    from levels.params import LevelParams
    from levels.verify import sliced_feed
    from pipeline.replay import build_feed
    feed, _, _ = build_feed(_cfg, symbol, data_dir, validate=False)
    feed = sliced_feed(feed, years)
    P = LevelParams.from_config(_cfg, symbol, json.loads(overrides_json) or None, use_h1=use_h1)
    book = LevelBook(P, symbol)
    book.advance(feed, len(feed.df["D1"]), len(feed.df["H1"]))
    price = float(feed.df["H1"]["close"].iloc[-1])
    rk = {r["uid"]: r for r in book.ranked(price, top=10**6)}
    rows = []
    for lv in book.active():
        r = rk.get(lv.uid)
        rows.append({"uid": lv.uid, "шар": lv.layer, "ціна": lv.price, "тип": lv.primary, "σ": round(r["sigma"], 2) if r else None,
                     "удари": lv.hits_eff, "стан": lv.status, "теги": ",".join(lv.tags), "до ціни, п": round((lv.price - price) / P.pip, 1),
                     "розклад σ": ", ".join(f"{k.replace('тип:', '')} {v:.1f}" for k, v in (r["parts"].items() if r else []) if v)})
    return pd.DataFrame(rows), price, {k: len(e.levels) for k, e in book.eng.items()}


def _lab(ctx):
    cfg = ctx["cfg"]
    c1, c2, c3 = st.columns(3)
    sym = c1.selectbox("Символ", list(cfg.symbols), key="lab_sym")
    years = c2.slider("Вікно історії, років (менше = швидше)", 0.5, 6.0, 2.0, 0.5, key="lab_years")
    only_d1 = c3.checkbox("Лише шар D1 (без H1)", False, key="lab_d1")
    L = cfg.raw["levels"]
    a, b, c = st.columns(3)
    eps_mode = a.selectbox("eps_mode", ["atr_frac", "fixed_pips", "points_legacy"], ["atr_frac", "fixed_pips", "points_legacy"].index(L["eps_mode"]), key="lab_em")
    eps_frac = b.slider("eps_atr_frac", 0.005, 0.15, float(L["eps_atr_frac"]), 0.005, key="lab_ef")
    eps_min = c.slider("eps_min_pips", 0.0, 5.0, float(L["eps_min_pips"]), 0.25, key="lab_emin")
    d, e, f, g = st.columns(4)
    kd = d.slider("fractal_k D1", 1, 5, int(L["fractal_k"]["D1"]), key="lab_kd")
    kh = e.slider("fractal_k H1", 1, 6, int(L["fractal_k"]["H1"]), key="lab_kh")
    mh = f.slider("min_hits", 2, 6, int(L["min_hits"]), key="lab_mh")
    hw = g.slider("h1_weight", 0.1, 1.0, float(L["h1_weight"]), 0.05, key="lab_hw")
    extra = st.text_area("Додаткові перевизначення (JSON), напр. {\"levels.weights.limit\": 1.5}", "{}", key="lab_extra", height=70)
    try:
        ov = json.loads(extra or "{}")
    except json.JSONDecodeError as ex:
        st.error(f"JSON: {ex}"); return
    ov.update({"levels.eps_mode": eps_mode, "levels.eps_atr_frac": eps_frac, "levels.eps_min_pips": eps_min,
               "levels.fractal_k": {"D1": kd, "H1": kh}, "levels.min_hits": mh, "levels.h1_weight": hw})
    files = [csv_path(ctx["data_dir"], sym, t) for t in ("H1", "D1")]
    if not all(p.exists() for p in files):
        st.info("Немає CSV для цього символу."); return
    mt = tuple(os.stat(p).st_mtime for p in files)
    if st.button("Порахувати", key="lab_go") or st.session_state.get("lab_done"):
        st.session_state["lab_done"] = True
        with st.spinner("Рахую рівні (пісочниця, конфіг не змінюється)…"):
            new, price, cnt = _lab_build(cfg, cfg.version, str(ctx["data_dir"]), sym, json.dumps(ov, sort_keys=True), not only_d1, years, mt)
            base, _, bcnt = _lab_build(cfg, cfg.version, str(ctx["data_dir"]), sym, "{}", True, years, mt)
        st.write(f"Ціна {price}. Активних рівнів — пісочниця: {cnt}; поточний конфіг: {bcnt}")
        key = lambda df: set(zip(df["шар"], df["ціна"].round(5))) if not df.empty else set()
        add, rem = key(new) - key(base), key(base) - key(new)
        m1, m2 = st.columns(2)
        m1.metric("З'явилось у пісочниці", len(add)); m2.metric("Зникло відносно поточного конфіга", len(rem))
        view = new[new["σ"].notna()].sort_values("σ", ascending=False).head(40).drop(columns=["uid"])
        st.markdown("**Топ-40 за σ у пісочниці**")
        st.dataframe(view, hide_index=True, use_container_width=True)
        if rem:
            st.markdown("**Є в поточному конфігу, немає в пісочниці**")
            st.dataframe(pd.DataFrame(sorted(rem), columns=["шар", "ціна"]), hide_index=True)
    st.divider()
    st.markdown("**Графік «кількість рівнів vs ε»** — шукайте плато: там ε ще не «склеює» різні рівні й уже не «розсипає» один")
    if st.button("Побудувати «рівні vs ε» (кілька прогонів, ~хвилина)", key="lab_eps"):
        pts = []
        prog = st.progress(0.0)
        grid = [0.005, 0.01, 0.02, 0.03, 0.05, 0.075, 0.10, 0.15]
        for k, g_ in enumerate(grid):
            o = dict(ov); o["levels.eps_mode"] = "atr_frac"; o["levels.eps_atr_frac"] = g_
            df, _, cnt = _lab_build(cfg, cfg.version, str(ctx["data_dir"]), sym, json.dumps(o, sort_keys=True), not only_d1, years, mt)
            pts.append({"eps_atr_frac": g_, "H1": cnt.get("H1", 0), "D1": cnt.get("D1", 0)})
            prog.progress((k + 1) / len(grid))
        st.line_chart(pd.DataFrame(pts).set_index("eps_atr_frac"))
        st.dataframe(pd.DataFrame(pts), hide_index=True)


# ---------------------------------------------------------------- Розмітка
def _labels(ctx):
    cfg, dbp = ctx["cfg"], ctx["db"]
    sym = st.selectbox("Символ", list(cfg.symbols), key="lb_sym")
    lv = db.q(dbp, "SELECT uid, layer, price, type, sigma, hits, status, created_bar FROM levels WHERE variant='base' AND symbol=? "
                   "AND status='active' ORDER BY sigma DESC LIMIT 150", (sym,))
    if lv.empty:
        st.info("Рівнів у БД немає — спершу replay S0+S1 (вкладка «Графік»)."); return
    labeled = db.q(dbp, "SELECT target_id, label FROM labels WHERE target_type='level' AND symbol=?", (sym,))
    done = set(labeled["target_id"]) if not labeled.empty else set()
    todo = lv[~lv["uid"].isin(done)]
    st.markdown("**Розмітка системних рівнів** (найсильніші першими): «вірний» = ви б самі провели такий рівень")
    if todo.empty:
        st.success("Усі показані рівні розмічено.")
    else:
        r = todo.iloc[0]
        st.write(f"**{r['layer']} {r['type']}** · ціна **{r['price']}** · σ {r['sigma']:.1f} · удари {r['hits']} · з {r['created_bar']}")
        b1, b2, b3 = st.columns(3)
        for col, lab, txt in ((b1, "true", "✔ вірний"), (b2, "false", "✘ хибний"), (b3, "skip", "пропустити")):
            if col.button(txt, key=f"lb_{lab}_{r['uid']}"):
                s = Store(dbp)
                s.execute("INSERT INTO labels(ts,variant,symbol,target_type,target_id,label,note) VALUES(datetime('now'),'base',?,?,?,?,'')",
                          (sym, "level", r["uid"], lab))
                s.close()
                st.rerun()
    with st.expander("Додати рівень, який система ПРОПУСТИЛА (для recall)"):
        m1, m2 = st.columns(2)
        price = m1.number_input("Ціна", value=float(lv["price"].iloc[0]), format="%.5f", key="lb_mp")
        day = m2.date_input("Дата, коли рівень уже був видимий", key="lb_md")
        if st.button("Додати пропущений", key="lb_add"):
            s = Store(dbp)
            s.execute("INSERT INTO labels(ts,variant,symbol,target_type,target_id,label,note) VALUES(datetime('now'),'base',?,?,?,?,?)",
                      (sym, "level", f"{sym}|{price:.5f}|{day}", "missed", str(day)))
            s.close()
            st.rerun()
    tol = st.slider("Допуск збігу для recall, піпсів", 1.0, 30.0, 8.0, key="lb_tol")
    allv = db.q(dbp, "SELECT price, created_bar, ended_bar FROM levels WHERE variant='base' AND symbol=?", (sym,))
    lab = db.q(dbp, "SELECT target_id, label, note FROM labels WHERE target_type='level' AND symbol=?", (sym,))
    pip = cfg.symbols[sym].pip_size
    t = int((lab["label"] == "true").sum()) if not lab.empty else 0
    f_ = int((lab["label"] == "false").sum()) if not lab.empty else 0
    missed = lab[lab["label"] == "missed"] if not lab.empty else pd.DataFrame()
    found = 0
    for r in missed.itertuples():
        pr = float(r.target_id.split("|")[1]); d = pd.Timestamp(r.note)
        sub = allv[(allv["price"].sub(pr).abs() <= tol * pip)]
        ok = any(pd.to_datetime(c, format="%Y.%m.%dT%H:%M") <= d + pd.Timedelta(days=1) and
                 (not isinstance(e, str) or pd.to_datetime(e, format="%Y.%m.%dT%H:%M") >= d) for c, e in zip(sub["created_bar"], sub["ended_bar"]))
        found += ok
    prec = t / (t + f_) if t + f_ else None
    ref = t + len(missed)
    rec = (t + found) / ref if ref else None
    a, b, c, d_ = st.columns(4)
    a.metric("Розмічено (✔+✘)", t + f_, help="Потрібно ≥ 50 на символ")
    b.metric("Precision", f"{prec:.0%}" if prec is not None else "—")
    c.metric("Пропущених вами", len(missed))
    d_.metric("Recall", f"{rec:.0%}" if rec is not None else "—")
    st.progress(min((t + f_) / 50, 1.0), text=f"Розмітка: {t + f_} з 50 для {sym}")
    st.caption("Це базова лінія: після зміни ε/ваг заново порівнюйте precision/recall на тих самих мітках.")


def widgets(ctx):
    t1, t2, t3 = st.tabs(["Графік", "Level Lab", "Розмітка"])
    with t1:
        _chart(ctx)
    with t2:
        _lab(ctx)
    with t3:
        _labels(ctx)
