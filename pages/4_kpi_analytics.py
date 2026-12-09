"""Modul 4 — KPI & Performance Analytics Dashboard (Eksisting vs Optimasi)."""
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from core.kpi import EXTRA_LABEL, KPI_LABEL, trips_table, verify
from core.ui import fmt, header, kpi_card, result_picker, scenario_bundle

header("KPI & Performance Analytics — Eksisting vs Setelah Optimasi")
result_picker()
ds, res, p, base, kpis = scenario_bundle()
if res is None or kpis.get("Eksisting") is None:
    st.info("Butuh hasil optimasi dan data jadwal driver (baseline) pada periode yang sama.")
    st.stop()

SC = [s for s in ["Eksisting", "Rute ulang (kunjungan sama)", "Optimasi periodik"] if s in kpis]
COL = {"Eksisting": "#9ca3af", "Rute ulang (kunjungan sama)": "#1f77b4", "Optimasi periodik": "#1f8a4c"}
pembanding = st.radio("Bandingkan eksisting dengan", SC[1:], horizontal=True, index=len(SC) - 2,
                      help="Rute ulang: kunjungan & tanggal sama dengan eksisting, hanya rute yang dioptimasi "
                           "(mengukur efek routing murni). Optimasi periodik: jadwal + rute baru dari data master.")
kb, ko = kpis["Eksisting"], kpis[pembanding]


def delta(key, arah):
    b, o = kb[key], ko[key]
    if not b:
        return "", None
    if o == b:
        return f"sama dengan eksisting ({fmt(b)})", None
    pct = (o - b) / b * 100
    good = None if arah == "info" else (pct < 0 if arah == "turun" else pct > 0)
    return f"{'▲' if pct > 0 else '▼'} {fmt(abs(pct))}% vs eksisting ({fmt(b)})", good


st.markdown(f"#### 8 KPI penelitian · periode {p.bulan:02d}/{p.tahun}")
cols = st.columns(4) + st.columns(4)
for col, (key, (lab, unit, arah)) in zip(cols, KPI_LABEL.items()):
    sub, good = delta(key, arah)
    kpi_card(col, lab, f"{fmt(ko[key])} {unit}", sub, good)

st.markdown("#### Tabel perbandingan")
rows = []
for labels in (KPI_LABEL, EXTRA_LABEL):
    for key, (lab, unit, arah) in labels.items():
        r = {"Indikator": lab, "Satuan": unit, "Arah baik": {"turun": "↓", "naik": "↑", "info": "–"}[arah]}
        for s in SC:
            r[s] = kpis[s][key]
        for s in SC[1:]:
            b = kpis["Eksisting"][key]
            r[f"Δ% {s.split(' (')[0]}"] = round((kpis[s][key] - b) / b * 100, 1) if b else None
        r["Kelompok"] = "KPI utama" if labels is KPI_LABEL else "Efisiensi"
        rows.append(r)
tab = pd.DataFrame(rows)


def color_delta(v, arah):
    if v is None or pd.isna(v) or arah == "–" or v == 0:
        return ""
    good = (v < 0) if arah == "↓" else (v > 0)
    return f"color: {'#15803d' if good else '#b91c1c'}; font-weight:600"


dcols = [c for c in tab.columns if c.startswith("Δ%")]
sty = tab.style.format({**{s: lambda x: fmt(x) for s in SC}, **{c: lambda x: "" if pd.isna(x) else f"{x:+.1f}%" for c in dcols}})
for c in dcols:
    sty = sty.apply(lambda col: [color_delta(v, a) for v, a in zip(col, tab["Arah baik"])], subset=[c])
st.dataframe(sty, hide_index=True, use_container_width=True, height=520)
st.download_button("Unduh tabel KPI (CSV)", tab.to_csv(index=False).encode("utf-8"), "perbandingan_kpi.csv")

st.markdown("#### Visualisasi")
g1, g2 = st.columns(2)
norm_keys = ["total_jarak_km", "total_waktu_jam", "jumlah_trip", "sampah_terangkut_kg", "km_per_ton", "menit_per_kunjungan"]
idx = pd.DataFrame([{"Indikator": (KPI_LABEL | EXTRA_LABEL)[k][0], "Skenario": s,
                     "Indeks": kpis[s][k] / kpis["Eksisting"][k] * 100} for k in norm_keys for s in SC])
g1.plotly_chart(px.bar(idx, y="Indikator", x="Indeks", color="Skenario", barmode="group", orientation="h",
                       color_discrete_map=COL, title="Indeks terhadap eksisting (eksisting = 100)")
                .add_vline(x=100, line_dash="dash", line_color="#6b7280")
                .update_layout(height=420, legend=dict(orientation="h", y=-0.15), yaxis_title=None),
                use_container_width=True)
pct = pd.DataFrame([{"Indikator": (KPI_LABEL)[k][0], "Skenario": s, "%": kpis[s][k]}
                    for k in ["utilisasi_pct", "layanan_wajib_pct", "kepatuhan_tw_pct"] for s in SC])
g2.plotly_chart(px.bar(pct, x="Indikator", y="%", color="Skenario", barmode="group", color_discrete_map=COL,
                       title="Indikator persentase", range_y=[0, 105], text_auto=".1f")
                .update_layout(height=420, legend=dict(orientation="h", y=-0.15), xaxis_title=None),
                use_container_width=True)

stops_of = {"Eksisting": base, "Optimasi periodik": res["stops_df"]}
if "rute_ulang" in res:
    stops_of["Rute ulang (kunjungan sama)"] = res["rute_ulang"]["stops_df"]
daily = []
for s in SC:
    t = trips_table(stops_of[s], ds, p.kapasitas_kg)
    d = t.groupby("tanggal").agg(jarak_km=("jarak_km", "sum"), muatan_kg=("muatan_kg", "sum"),
                                  trip=("trip", "size")).reset_index()
    daily.append(d.assign(Skenario=s))
daily = pd.concat(daily)
g3, g4 = st.columns(2)
g3.plotly_chart(px.line(daily, x="tanggal", y="jarak_km", color="Skenario", markers=True, color_discrete_map=COL,
                        title="Jarak tempuh per hari (km)").update_layout(height=340, legend=dict(orientation="h", y=-0.25),
                                                                         xaxis_title=None), use_container_width=True)
g4.plotly_chart(px.line(daily, x="tanggal", y="muatan_kg", color="Skenario", markers=True, color_discrete_map=COL,
                        title="Sampah terangkut per hari (kg)").update_layout(height=340, legend=dict(orientation="h", y=-0.25),
                                                                             xaxis_title=None), use_container_width=True)

util = pd.concat([trips_table(stops_of[s], ds, p.kapasitas_kg).assign(Skenario=s) for s in SC])
st.plotly_chart(px.box(util, x="Skenario", y="utilisasi_pct", color="Skenario", color_discrete_map=COL, points="outliers",
                       title="Sebaran utilisasi kapasitas per trip (%)").update_layout(height=320, showlegend=False),
                use_container_width=True)

st.markdown("#### Verifikasi kelayakan solusi optimasi periodik")
v = verify(res["stops_df"], res["requests_df"], p)
v["Status"] = ["✅ Lolos" if x == 0 else ("⚠️ Info" if "tidak terlayani" in n else "❌ Gagal")
               for x, n in zip(v.Pelanggaran, v.Pemeriksaan)]
st.dataframe(v, hide_index=True, use_container_width=True)
with st.expander("Asumsi perhitungan"):
    st.markdown(f"""
- **Eksisting** direkonstruksi dari jadwal driver {p.bulan:02d}/{p.tahun}: urutan kunjungan = urutan baris Excel,
  jumlah trip = rit tercatat (minimal sesuai kapasitas), berangkat pukul 08:00.
- Jarak & waktu semua skenario dihitung dari **matriks yang sama**, sehingga perbandingannya setara.
- Sampah terangkut memakai **estimasi demand master** untuk semua skenario (realisasi kg eksisting hanya informasi).
- Layanan wajib/opsional dihitung per BSU: min(jumlah kunjungan, kebutuhan kunjungan bulan itu).
- Waktu layanan {p.service_menit} menit/titik, bongkar {p.bongkar_menit} menit, kapasitas {fmt(p.kapasitas_kg, 0)} kg/trip,
  maks. {p.maks_trip} trip/hari, jam operasional 08:00–17:00.
- GLS adalah metaheuristik: hasil = solusi feasible terbaik dalam batas waktu {p.time_limit_detik} detik/minggu,
  bukan jaminan optimum global.
""")
