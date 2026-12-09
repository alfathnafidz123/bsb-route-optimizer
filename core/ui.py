"""Komponen tampilan bersama untuk semua halaman dashboard."""
from __future__ import annotations

import os
from datetime import datetime, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from .baseline import load_baseline
from .data import load_dataset
from .kpi import compute_kpi
from .solver import Params
from .store import list_results, load_result

GREEN = "#1f8a4c"
VEHICLE_COLORS = ["#1f77b4", "#2ca02c", "#e8a33d", "#9467bd", "#d62728", "#17becf"]
PRI_COLORS = {"Wajib": "#1f8a4c", "Opsional": "#e8a33d", "Depot": "#111827"}

CSS = """
<style>
.block-container {padding-top: 3rem; padding-bottom: 1rem;}
.bsb-header {display:flex; align-items:center; gap:14px; padding:10px 16px; border-radius:10px;
  background: linear-gradient(90deg, #0f5132 0%, #1f8a4c 100%); color:white; margin-bottom:14px;}
.bsb-header .t1 {font-size:20px; font-weight:700; line-height:1.2}
.bsb-header .t2 {font-size:13px; opacity:.85}
.kpi-card {border:1px solid #e5e7eb; border-radius:10px; padding:10px 14px; background:white;}
.kpi-card .lbl {font-size:12px; color:#6b7280}
.kpi-card .val {font-size:22px; font-weight:700; color:#111827}
.kpi-card .sub {font-size:12px; color:#6b7280}
.kpi-card .up {color:#15803d} .kpi-card .down {color:#b91c1c}
</style>
"""


def header(title: str, subtitle: str = "CVRPTW · Bank Sampah Bersinar") -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown(f"<div class='bsb-header'><div style='font-size:30px'>♻</div><div>"
                f"<div class='t1'>{title}</div><div class='t2'>{subtitle}</div></div></div>",
                unsafe_allow_html=True)


def kpi_card(col, label: str, value, sub: str = "", good: bool | None = None) -> None:
    cls = "" if good is None else ("up" if good else "down")
    col.markdown(f"<div class='kpi-card'><div class='lbl'>{label}</div><div class='val'>{value}</div>"
                 f"<div class='sub {cls}'>{sub}</div></div>", unsafe_allow_html=True)


def fmt(x, dec=1) -> str:
    try:
        if float(x).is_integer() and abs(x) >= 1:
            dec = 0
        return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return str(x)


def menit_ke_jam(m: float) -> str:
    m = int(round(m))
    return f"{m // 60:02d}:{m % 60:02d}"


# ------------------------------------------------------------------ data bersama (cache)
@st.cache_data(show_spinner="Memuat data master...")
def get_dataset():
    return load_dataset()


def params_from(res: dict) -> Params:
    d = {k: v for k, v in res["params"].items() if k in Params.__dataclass_fields__}
    d["hari_kerja"] = tuple(d.get("hari_kerja", (0, 1, 2, 3, 4, 5)))
    return Params(**d)


@st.cache_data(show_spinner="Memuat hasil optimasi...")
def get_result(path: str, mtime: float):
    return load_result(path)


def active_result():
    files = list_results()
    if not files:
        return None
    if "hasil_aktif" not in st.session_state or st.session_state.hasil_aktif not in [str(f) for f in files]:
        st.session_state.hasil_aktif = str(files[0])
    path = st.session_state.hasil_aktif
    import os
    return get_result(path, os.path.getmtime(path))


@st.cache_data(show_spinner="Merekonstruksi rute eksisting...")
def get_baseline(_ds, tahun: int, bulan: int, key: str):
    res = active_result()
    return load_baseline(_ds, params_from(res))


def scenario_bundle():
    """Mengembalikan (ds, res, params, baseline_df, dict KPI per skenario)."""
    ds = get_dataset()
    res = active_result()
    if res is None:
        return ds, None, None, None, None
    p = params_from(res)
    base = get_baseline(ds, p.tahun, p.bulan, st.session_state.hasil_aktif + res.get("dibuat", ""))
    q = res["requests_df"]
    k = {"Eksisting": compute_kpi(base, q, ds, p) if len(base) else None,
         "Optimasi periodik": compute_kpi(res["stops_df"], q, ds, p)}
    if "rute_ulang" in res:
        k["Rute ulang (kunjungan sama)"] = compute_kpi(res["rute_ulang"]["stops_df"], q, ds, p)
    return ds, res, p, base, k


def result_picker(sidebar=True) -> None:
    files = list_results()
    if not files:
        return
    tgt = st.sidebar if sidebar else st
    names = {str(f): f.stem.replace("hasil_", "Periode ") for f in files}
    cur = st.session_state.get("hasil_aktif", str(files[0]))
    st.session_state.hasil_aktif = tgt.selectbox("Hasil optimasi aktif", list(names), format_func=names.get,
                                                 index=list(names).index(cur) if cur in names else 0)


# ------------------------------------------------------------------ peta & gantt
MAP_STYLE = os.environ.get("BSB_MAP_STYLE", "carto-positron")  # "white-bg" bila offline


def map_style() -> str:
    return st.session_state.get("map_style", MAP_STYLE)


def fit_map(fig: go.Figure) -> go.Figure:
    """Atur pusat & zoom agar semua titik pada peta terlihat."""
    import math
    lats = [float(y) for t in fig.data if t.lat is not None for y in t.lat if y is not None]
    lons = [float(x) for t in fig.data if t.lon is not None for x in t.lon if x is not None]
    if len(lats) < 2:
        return fig
    lon_span = max(max(lons) - min(lons), 0.003)
    lat_span = max(max(lats) - min(lats), 0.003)
    # zoom web-mercator: 360 derajat = 512 * 2^zoom piksel; asumsi area peta ±650 x 460 piksel
    zoom = min(math.log2(360 * 650 / (512 * lon_span)), math.log2(360 * 460 / (512 * lat_span))) - 0.6
    zoom = max(8.0, min(15.0, zoom))
    fig.update_layout(map=dict(center=dict(lat=(max(lats) + min(lats)) / 2, lon=(max(lons) + min(lons)) / 2), zoom=zoom))
    return fig


def base_map(ds, zoom=10.5, height=520) -> go.Figure:
    d = ds.bsu.iloc[0]
    fig = go.Figure(go.Scattermap(lat=[d.lat], lon=[d.lng], mode="markers+text", text=["DEPOT PUSAT"],
                                  textposition="top right", marker=dict(size=16, color="#111827", symbol="circle"),
                                  name="Depot", hovertext=["DEPOT PUSAT BANK SAMPAH BERSINAR"], hoverinfo="text"))
    fig.update_layout(map=dict(style=map_style(), center=dict(lat=float(d.lat), lon=float(d.lng)), zoom=zoom),
                      height=height, margin=dict(l=0, r=0, t=0, b=0),
                      legend=dict(orientation="h", y=0.01, x=0.01, bgcolor="rgba(255,255,255,0.85)"))
    return fig


def draw_routes(fig: go.Figure, ds, stops: pd.DataFrame, armada: list[str], color_override: str | None = None,
                label_prefix: str = "") -> go.Figure:
    pos = ds.bsu.set_index("node")[["lat", "lng"]]
    for (kend, trip), g in stops.groupby(["kendaraan", "trip"], sort=True):
        g = g.sort_values("urutan")
        i = armada.index(kend) if kend in armada else 0
        color = color_override or VEHICLE_COLORS[i % len(VEHICLE_COLORS)]
        nodes = [0] + list(g.node)
        short = " ".join(str(kend).split()[-2:])
        fig.add_trace(go.Scattermap(
            lat=pos.loc[nodes, "lat"], lon=pos.loc[nodes, "lng"], mode="lines",
            line=dict(width=2 if color_override else (4 if trip == 1 else 2.5), color=color),
            opacity=0.55 if color_override else (0.9 if trip == 1 else 0.7),
            name=f"{label_prefix}{short} · trip {trip}", hoverinfo="name", legendgroup=f"{label_prefix}{kend}"))
        c = g[g.node > 0]
        hover = [f"<b>{r.urutan}. {r.nama}</b><br>{kend} · trip {trip}<br>Prioritas: {r.prioritas}<br>"
                 f"Estimasi: {fmt(r.demand_kg)} kg<br>TW: {menit_ke_jam(r.tw_mulai)}–{menit_ke_jam(r.tw_selesai)}<br>"
                 f"Tiba: {menit_ke_jam(r.tiba)} · mulai {menit_ke_jam(r.mulai)}" for r in c.itertuples()]
        fig.add_trace(go.Scattermap(
            lat=pos.loc[c.node, "lat"], lon=pos.loc[c.node, "lng"], mode="markers",
            marker=dict(size=7 if color_override else 11, color=color), hovertext=hover, hoverinfo="text",
            showlegend=False, legendgroup=f"{label_prefix}{kend}"))
    return fig


def point_map(ds, df: pd.DataFrame, color_col: str, color_map: dict, size_col: str | None = None,
              height=540) -> go.Figure:
    fig = base_map(ds, height=height)
    for key, g in df.groupby(color_col):
        size = 6 + (g[size_col].clip(upper=1000) / 80) if size_col else 8
        fig.add_trace(go.Scattermap(
            lat=g.lat, lon=g.lng, mode="markers", name=str(key),
            marker=dict(size=size, color=color_map.get(key, "#6b7280"), opacity=0.8),
            hovertext=[f"<b>{r.nama}</b><br>{r.frekuensi} · {r.prioritas}<br>{fmt(r.demand_kg)} kg<br>{r.hari_teks}"
                       for r in g.itertuples()], hoverinfo="text"))
    return fig


def gantt(stops: pd.DataFrame, ds, tanggal: str, title="Visualisasi jadwal") -> go.Figure:
    import numpy as np
    tm = np.rint(ds.time_min)
    day = datetime.fromisoformat(tanggal)
    to_dt = lambda mnt: day + timedelta(minutes=float(mnt))
    segs = []
    for (kend, trip), g in stops[stops.tanggal == tanggal].groupby(["kendaraan", "trip"]):
        g = g.sort_values("urutan")
        prev_node, prev_end = 0, None
        for r in g.itertuples():
            depart = (r.tiba - tm[prev_node, r.node]) if prev_end is None else prev_end
            segs.append((kend, "Perjalanan", depart, r.tiba, f"Trip {trip} → {r.nama}"))
            if r.mulai > r.tiba + 0.1:
                segs.append((kend, "Menunggu", r.tiba, r.mulai, f"Tunggu TW {r.nama}"))
            segs.append((kend, "Layanan" if r.node else "Bongkar di depot", r.mulai, r.selesai,
                         f"Trip {trip} · {r.urutan}. {r.nama}"))
            prev_node, prev_end = r.node, r.selesai
    colors = {"Perjalanan": "#2ca02c", "Layanan": "#1f77b4", "Menunggu": "#e8a33d", "Bongkar di depot": "#6b7280"}
    fig = go.Figure()
    for jenis, c in colors.items():
        s = [x for x in segs if x[1] == jenis]
        if not s:
            continue
        fig.add_trace(go.Bar(
            y=[x[0] for x in s], x=[(x[3] - x[2]) * 60000 for x in s], base=[to_dt(x[2]) for x in s],
            orientation="h", name=jenis, marker_color=c, hovertext=[x[4] for x in s],
            hovertemplate="%{hovertext}<br>%{base|%H:%M} – durasi %{customdata} mnt<extra></extra>",
            customdata=[round(x[3] - x[2]) for x in s]))
    fig.update_layout(barmode="overlay", title=title, height=110 + 45 * max(1, stops[stops.tanggal == tanggal].kendaraan.nunique()),
                      margin=dict(l=10, r=10, t=40, b=10), legend=dict(orientation="h", y=-0.25),
                      xaxis=dict(type="date", tickformat="%H:%M"), yaxis=dict(title=None))
    return fig


def gauge(value: float, title: str) -> go.Figure:
    fig = go.Figure(go.Indicator(
        mode="gauge+number", value=value, number={"suffix": "%"}, title={"text": title, "font": {"size": 14}},
        gauge={"axis": {"range": [0, 100]}, "bar": {"color": GREEN},
               "steps": [{"range": [0, 60], "color": "#fde2e1"}, {"range": [60, 85], "color": "#fef3c7"},
                         {"range": [85, 100], "color": "#dcfce7"}]}))
    fig.update_layout(height=200, margin=dict(l=20, r=20, t=40, b=10))
    return fig
