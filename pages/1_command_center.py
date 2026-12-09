"""Modul 1 — Unified Command Center & Peta GIS Interaktif (Routing & Scheduling Planner)."""
import datetime as dt

import plotly.express as px
import streamlit as st

from core.baseline import load_baseline
from core.kpi import trips_table
from core.solver import Params, optimize, optimize_same_visits
from core.store import save_result
from core.ui import (fit_map, VEHICLE_COLORS, base_map, draw_routes, fmt, gantt, gauge, get_dataset, header, kpi_card,
                     menit_ke_jam, result_picker, scenario_bundle)

HARI_PENDEK = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]
header("Command Center & Peta GIS — Routing & Scheduling Planner")
ds = get_dataset()

# ------------------------------------------------------------------ parameter & eksekusi
with st.sidebar:
    st.markdown("#### Parameter optimasi")
    with st.form("param"):
        c1, c2 = st.columns(2)
        tahun = c1.number_input("Tahun", 2024, 2030, 2026)
        bulan = c2.number_input("Bulan", 1, 12, 9)
        armada_txt = st.text_area("Armada (satu per baris)",
                                  "GRANMAX PUTIH D 8534 ZJ\nGRANMAX HITAM D 8418 ZA\nGRANMAX PUTIH D 8978 VO", height=90)
        c1, c2 = st.columns(2)
        kap = c1.number_input("Kapasitas (kg/trip)", 100, 5000, 1000, step=50)
        trip = c2.number_input("Maks. trip/hari", 1, 4, 2)
        c1, c2 = st.columns(2)
        jm = c1.time_input("Jam mulai", value=dt.time(8, 0), step=1800)
        js = c2.time_input("Jam selesai", value=dt.time(17, 0), step=1800)
        c1, c2 = st.columns(2)
        svc = c1.number_input("Layanan (menit/titik)", 5, 60, 15)
        bkr = c2.number_input("Bongkar (menit)", 0, 120, 30)
        tl = st.slider("Batas waktu solver per minggu (detik)", 10, 300, 30, step=10)
        pen = st.number_input("Penalti opsional (km per kg)", 0.0, 2.0, 0.15, step=0.05)
        st.caption("Algoritma: OR-Tools Routing · First solution PATH_CHEAPEST_ARC · Guided Local Search")
        run = st.form_submit_button("JALANKAN OPTIMASI", type="primary", use_container_width=True)
    result_picker()

if run:
    p = Params(tahun=int(tahun), bulan=int(bulan), armada=[a.strip() for a in armada_txt.splitlines() if a.strip()],
               kapasitas_kg=float(kap), maks_trip=int(trip), service_menit=int(svc), bongkar_menit=int(bkr),
               time_limit_detik=int(tl), penalti_opsional_per_kg=float(pen),
               jam_mulai=(jm.hour * 60 + jm.minute) if jm else 480, jam_selesai=(js.hour * 60 + js.minute) if js else 1020)
    bar = st.progress(0.0, "Menyiapkan service request...")
    res = optimize(ds, p, lambda f, m: bar.progress(f * 0.75, m))
    base = load_baseline(ds, p)
    if len(base):
        p2 = Params(**{**p.__dict__, "time_limit_detik": max(3, p.time_limit_detik // 6)})
        res["rute_ulang"] = optimize_same_visits(ds, p2, base, lambda f, m: bar.progress(0.75 + f * 0.25, m))
    path = save_result(res)
    st.session_state.hasil_aktif = str(path)
    st.cache_data.clear()
    bar.empty()
    st.success(f"Optimasi selesai dan disimpan ke {path.name}")

ds, res, p, base, kpis = scenario_bundle()
if res is None:
    st.info("Belum ada hasil optimasi. Atur parameter di panel kiri lalu klik **Jalankan Optimasi**.")
    st.stop()

scen = st.radio("Tampilkan skenario", ["Optimasi periodik", "Rute ulang (kunjungan sama)", "Eksisting"],
                horizontal=True, help="Optimasi periodik = jadwal + rute baru dari data master. "
                                      "Rute ulang = kunjungan & tanggal sama dengan eksisting, hanya urutan rute dioptimasi.")
stops = {"Optimasi periodik": res["stops_df"], "Eksisting": base,
         "Rute ulang (kunjungan sama)": res.get("rute_ulang", {}).get("stops_df", res["stops_df"])}[scen]
k = kpis[scen]
armada = p.armada if scen != "Eksisting" else sorted(base.kendaraan.unique())

# ------------------------------------------------------------------ ringkasan solusi
st.markdown(f"**Ringkasan solusi · periode {p.bulan:02d}/{p.tahun} · {scen}** "
            f"<span style='color:#6b7280'>(dibuat {res.get('dibuat', '-')})</span>", unsafe_allow_html=True)
c = st.columns(6)
kpi_card(c[0], "Total jarak", f"{fmt(k['total_jarak_km'])} km", f"{fmt(k['km_per_ton'], 1)} km/ton")
kpi_card(c[1], "Total waktu", f"{fmt(k['total_waktu_jam'])} jam", f"{fmt(k['menit_per_kunjungan'])} mnt/kunjungan")
kpi_card(c[2], "Sampah terangkut", f"{fmt(k['sampah_terangkut_kg'] / 1000, 1)} ton", "estimasi demand")
kpi_card(c[3], "Jumlah trip", f"{k['jumlah_trip']}", f"{k['hari_kendaraan']} hari-kendaraan")
kpi_card(c[4], "Kunjungan", f"{k['kunjungan']}", f"{fmt(k['titik_per_trip'], 1)} titik/trip")
kpi_card(c[5], "Layanan wajib", f"{fmt(k['layanan_wajib_pct'])}%",
         f"{k['wajib_terlayani']} dari {k['wajib_total']} kebutuhan")

# ------------------------------------------------------------------ filter + peta
dates = sorted(stops.tanggal.unique())
f1, f2, f3 = st.columns([1.2, 2.5, 1])
tgl = f1.selectbox("Tanggal", dates, format_func=lambda d: f"{d} ({HARI_PENDEK[dt.date.fromisoformat(d).weekday()]})")
kend = f2.multiselect("Kendaraan", armada, default=armada)
compare = f3.toggle("Bandingkan rute eksisting", value=False, disabled=scen == "Eksisting")
day = stops[(stops.tanggal == tgl) & stops.kendaraan.isin(kend)]

left, right = st.columns([2.3, 1])
with left:
    m = base_map(ds)
    if compare and base is not None:
        draw_routes(m, ds, base[base.tanggal == tgl], sorted(base.kendaraan.unique()), color_override="#6b7280",
                    label_prefix="Eksisting · ")
    draw_routes(m, ds, day, armada)
    st.plotly_chart(fit_map(m), use_container_width=True, config={"scrollZoom": True})
    st.caption("Garis tebal = trip ke-1, garis tipis = trip ke-2 dst."
               + (" Abu-abu = rute eksisting." if compare else "")
               + " Garis menghubungkan urutan kunjungan (bukan jalur jalan); jarak dihitung dari matriks.")
with right:
    st.markdown("**Daftar rute**")
    tt = trips_table(day, ds, p.kapasitas_kg)
    if tt.empty:
        st.caption("Tidak ada rute pada tanggal/kendaraan ini.")
    for r in tt.itertuples():
        with st.expander(f"{r.kendaraan.split()[-2]} {r.kendaraan.split()[-1]} · Trip {r.trip} — "
                         f"{fmt(r.jarak_km)} km · {fmt(r.muatan_kg, 0)} kg"):
            g = day[(day.kendaraan == r.kendaraan) & (day.trip == r.trip)].sort_values("urutan")
            st.caption(f"Berangkat {menit_ke_jam(r.berangkat)} · kembali {menit_ke_jam(r.kembali)} · "
                       f"utilisasi {fmt(r.utilisasi_pct)}%")
            st.dataframe(g.assign(tiba=g.tiba.map(menit_ke_jam))[["urutan", "nama", "demand_kg", "tiba", "prioritas"]],
                         hide_index=True, use_container_width=True,
                         column_config={"urutan": "No", "nama": "BSU", "demand_kg": "kg", "tiba": "Tiba"})

# ------------------------------------------------------------------ gantt + grafik kecil
st.plotly_chart(gantt(day, ds, tgl, f"Visualisasi jadwal rute · {tgl}"), use_container_width=True)
c1, c2, c3 = st.columns([1.4, 1.4, 1])
trips_all = trips_table(stops, ds, p.kapasitas_kg)
util_day = trips_all.groupby("tanggal").utilisasi_pct.mean().reset_index()
c1.plotly_chart(px.bar(util_day, x="tanggal", y="utilisasi_pct", title="Utilisasi kapasitas armada per hari (%)",
                       color_discrete_sequence=["#1f8a4c"]).update_layout(height=260, margin=dict(t=40, b=10),
                                                                         xaxis_title=None, yaxis_title=None),
                use_container_width=True)
kg_day = stops[stops.node > 0].groupby(["tanggal", "kendaraan"]).demand_kg.sum().reset_index()
c2.plotly_chart(px.bar(kg_day, x="tanggal", y="demand_kg", color="kendaraan", title="Muatan per hari per kendaraan (kg)",
                       color_discrete_sequence=VEHICLE_COLORS).update_layout(height=260, margin=dict(t=40, b=10),
                                                                            xaxis_title=None, yaxis_title=None,
                                                                            showlegend=False),
                use_container_width=True)
c3.plotly_chart(gauge(k["kepatuhan_tw_pct"], "Kepatuhan time window"), use_container_width=True)
