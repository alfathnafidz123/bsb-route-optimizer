"""Modul 5 — Operational Monitoring & Download Rekap (Hilirisasi Laporan)."""
import datetime as dt

import pandas as pd
import plotly.express as px
import streamlit as st

from core.export import jadwal_driver, rekap_excel
from core.kpi import trips_table
from core.ui import fmt, header, kpi_card, menit_ke_jam, result_picker, scenario_bundle

header("Operational Monitoring & Download Rekap")
result_picker()
ds, res, p, base, kpis = scenario_bundle()
if res is None:
    st.info("Belum ada hasil optimasi.")
    st.stop()

scen = st.radio("Sumber jadwal", ["Optimasi periodik", "Rute ulang (kunjungan sama)", "Eksisting"], horizontal=True)
stops = {"Optimasi periodik": res["stops_df"], "Eksisting": base,
         "Rute ulang (kunjungan sama)": res.get("rute_ulang", {}).get("stops_df", res["stops_df"])}[scen]
trips = trips_table(stops, ds, p.kapasitas_kg)

# ------------------------------------------------------------------ kalender beban
st.markdown("#### Kalender beban armada (kg per hari)")
cal = stops[stops.node > 0].groupby(["kendaraan", "tanggal"]).demand_kg.sum().unstack(fill_value=0)
fig = px.imshow(cal, color_continuous_scale="Greens", aspect="auto", text_auto=".0f",
                labels=dict(color="kg", x="", y=""))
fig.update_layout(height=120 + 45 * len(cal), margin=dict(l=10, r=10, t=10, b=10))
st.plotly_chart(fig, use_container_width=True)

# ------------------------------------------------------------------ jadwal harian
st.markdown("#### Jadwal harian per kendaraan")
dates = sorted(stops.tanggal.unique())
tgl = st.select_slider("Tanggal", dates, value=dates[0])
day = stops[stops.tanggal == tgl]
tday = trips[trips.tanggal == tgl]
c = st.columns(4)
kpi_card(c[0], "Kendaraan beroperasi", day.kendaraan.nunique(), f"{len(tday)} trip")
kpi_card(c[1], "Titik dikunjungi", int((day.node > 0).sum()), "")
kpi_card(c[2], "Estimasi muatan", f"{fmt(day.demand_kg.sum(), 0)} kg", "")
kpi_card(c[3], "Jarak tempuh", f"{fmt(day.jarak_dari_sebelumnya_km.sum())} km",
         f"kembali terakhir {menit_ke_jam(tday.kembali.max())}" if len(tday) else "")

jd = jadwal_driver(day, ds)
for kend, g in jd.groupby("Kendaraan"):
    with st.expander(f"{kend} — {len(g)} titik · {fmt(g['Estimasi (kg)'].sum(), 0)} kg", expanded=False):
        st.dataframe(g.drop(columns=["Tanggal", "Kendaraan"]), hide_index=True, use_container_width=True,
                     column_config={"Link Maps": st.column_config.LinkColumn(display_text="buka")})
        teks = [f"*JADWAL {kend}* — {tgl}"]
        for r in g.to_dict("records"):
            teks.append(f"{r['Trip']}.{r['Urutan']} {r['Nama BSU']} ({r['Estimasi (kg)']:g} kg) ± {r['Estimasi tiba']}"
                        f" | {r['Kontak']} | {r['Link Maps']}")
        st.text_area("Teks siap kirim ke grup WA operasional", "\n".join(teks), height=150, key=f"wa_{kend}")

# ------------------------------------------------------------------ rekap
st.markdown("#### Rekap per hari")
rk = trips.groupby("tanggal").agg(kendaraan=("kendaraan", "nunique"), trip=("trip", "size"), titik=("titik", "sum"),
                                  muatan_kg=("muatan_kg", "sum"), jarak_km=("jarak_km", "sum"),
                                  utilisasi_pct=("utilisasi_pct", "mean"), kembali_terakhir=("kembali", "max")).reset_index()
rk["kembali_terakhir"] = rk.kembali_terakhir.map(menit_ke_jam)
st.dataframe(rk.round(1), hide_index=True, use_container_width=True, height=300)

unserved = res["requests_df"][~res["requests_df"].terlayani]
with st.expander(f"Request belum terlayani pada optimasi periodik ({len(unserved)})"):
    st.dataframe(unserved[["nama", "prioritas", "demand_kg", "kunjungan_ke", "tanggal_awal", "tanggal_akhir"]],
                 hide_index=True, use_container_width=True)

st.markdown("#### Download")
c1, c2, c3 = st.columns(3)
c1.download_button("📊 Rekap lengkap (Excel)", rekap_excel(res, base, kpis, ds, p),
                   f"rekap_optimasi_{p.tahun}-{p.bulan:02d}.xlsx",
                   "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary",
                   use_container_width=True)
c2.download_button(f"🗓️ Jadwal {scen} (CSV)", jadwal_driver(stops, ds).to_csv(index=False).encode("utf-8"),
                   f"jadwal_{scen.split()[0].lower()}_{p.tahun}-{p.bulan:02d}.csv", "text/csv", use_container_width=True)
c3.download_button(f"🚚 Jadwal {tgl} (CSV)", jd.to_csv(index=False).encode("utf-8"), f"jadwal_{tgl}.csv", "text/csv",
                   use_container_width=True)
st.caption("Excel berisi: Ringkasan KPI, Jadwal Optimasi, Rekap Trip (optimasi & eksisting), Request Tidak Terlayani, "
           "Verifikasi Kelayakan, Jadwal Rute Ulang, dan Parameter.")
