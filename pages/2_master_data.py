"""Modul 2 — Master Data & Parameter Pengelolaan BSU."""
import pandas as pd
import plotly.express as px
import streamlit as st

from core.data import FREKUENSI, HARI, MASTER_FILE, PRIORITAS, data_quality, save_overrides
from core.requests import generate_requests, requests_frame
from core.ui import fit_map, PRI_COLORS, point_map, fmt, get_dataset, header, kpi_card, menit_ke_jam

header("Master Data & Parameter Pengelolaan BSU")
ds = get_dataset()
bsu = ds.bsu[ds.bsu.node > 0].copy()

q = data_quality(ds)
c = st.columns(6)
kpi_card(c[0], "Jumlah BSU", q["jumlah_bsu"], "node 1–525 + depot")
kpi_card(c[1], "Koordinat lengkap", f"{q['koordinat_lengkap'] * 100:.0f}%", "lat/long terisi")
kpi_card(c[2], "Dalam wilayah", f"{q['koordinat_dalam_wilayah'] * 100:.0f}%", "Bandung Raya")
kpi_card(c[3], "Demand terisi", f"{q['demand_terisi'] * 100:.0f}%", "estimasi kg/trip")
kpi_card(c[4], "Matriks lengkap", f"{q['matriks_lengkap'] * 100:.0f}%", "jarak & waktu")
kpi_card(c[5], "Demand > kapasitas", q["demand_lebih_kapasitas"], "dipecah otomatis (split)")

tab1, tab2, tab3 = st.tabs(["Tabel & parameter BSU", "Peta sebaran", "Ringkasan kebutuhan kunjungan"])

with tab1:
    f1, f2, f3, f4 = st.columns([2, 1.2, 1.2, 1.2])
    cari = f1.text_input("Cari nama / kode", "")
    fpri = f2.multiselect("Prioritas", PRIORITAS, default=PRIORITAS)
    ffr = f3.multiselect("Frekuensi", FREKUENSI, default=FREKUENSI)
    fhari = f4.multiselect("Hari", HARI[:6])
    view = bsu[bsu.prioritas.isin(fpri) & bsu.frekuensi.isin(ffr)]
    if cari:
        view = view[view.nama.str.contains(cari, case=False) | view.kode.str.contains(cari, case=False)]
    if fhari:
        idx = [HARI.index(h) for h in fhari]
        view = view[view.hari.map(lambda hs: any(h in hs for h in idx))]
    view = view.assign(jam=view.tw_mulai.map(menit_ke_jam) + "–" + view.tw_selesai.map(menit_ke_jam))
    st.caption(f"{len(view)} BSU ditampilkan. Kolom **Frekuensi, Prioritas, Demand, Aktif** dapat diubah; "
               "klik *Simpan parameter* lalu jalankan ulang optimasi.")
    edited = st.data_editor(
        view[["node", "nama", "kode", "kategori", "hari_teks", "jam", "frekuensi", "prioritas", "demand_kg",
              "aktif", "catatan", "alamat"]],
        hide_index=True, use_container_width=True, height=430, disabled=["node", "nama", "kode", "kategori",
                                                                         "hari_teks", "jam", "catatan", "alamat"],
        column_config={
            "node": "Node", "nama": "Nama BSU", "kode": "Kode", "kategori": "Kategori (asli)",
            "hari_teks": "Hari jemput", "jam": "Time window",
            "frekuensi": st.column_config.SelectboxColumn("Frekuensi", options=FREKUENSI, required=True),
            "prioritas": st.column_config.SelectboxColumn("Prioritas", options=PRIORITAS, required=True),
            "demand_kg": st.column_config.NumberColumn("Demand (kg)", min_value=0, step=1),
            "aktif": st.column_config.CheckboxColumn("Aktif"),
            "alamat": st.column_config.LinkColumn("Maps", display_text="buka"),
        })
    b1, b2, b3 = st.columns([1, 1, 3])
    if b1.button("Simpan parameter", type="primary"):
        upd = bsu.set_index("node")
        upd.update(edited.set_index("node")[["frekuensi", "prioritas", "demand_kg", "aktif"]])
        save_overrides(upd.reset_index())
        st.cache_data.clear()
        st.success("Parameter tersimpan ke data/parameter_bsu.csv. Jalankan ulang optimasi di Command Center.")
    b2.download_button("Ekspor CSV", view.drop(columns=["hari"]).to_csv(index=False).encode("utf-8"),
                       "master_bsu.csv", "text/csv")
    with b3.popover("Impor master data baru (.xlsx)"):
        up = st.file_uploader("Format sama dengan MASTER_DATA_BANK_SAMPAH_BERSINAR.xlsx (3 sheet)", type="xlsx")
        if up and st.button("Ganti data master"):
            MASTER_FILE.write_bytes(up.getvalue())
            st.cache_data.clear()
            st.success("Data master diganti. Muat ulang halaman.")

with tab2:
    color_by = st.radio("Warna berdasarkan", ["Prioritas", "Frekuensi"], horizontal=True)
    fcol = {"Mingguan": "#d62728", "2 Mingguan": "#e8a33d", "3 Mingguan": "#9467bd", "Bulanan": "#1f77b4"}
    m = point_map(ds, bsu, "prioritas" if color_by == "Prioritas" else "frekuensi",
                  PRI_COLORS if color_by == "Prioritas" else fcol, size_col="demand_kg")
    st.plotly_chart(fit_map(m), use_container_width=True, config={"scrollZoom": True})
    st.caption("Ukuran titik = estimasi demand. Klik legenda untuk menyembunyikan/menampilkan kelompok.")

with tab3:
    c1, c2 = st.columns(2)
    tahun = c1.number_input("Tahun", 2024, 2030, 2026, key="t_req")
    bulan = c2.number_input("Bulan", 1, 12, 9, key="b_req")
    reqs, weeks = generate_requests(ds, int(tahun), int(bulan))
    rf = requests_frame(reqs)
    c = st.columns(4)
    kpi_card(c[0], "Kebutuhan kunjungan", len(rf[rf.bagian == 1]), f"{len(weeks)} minggu kerja")
    kpi_card(c[1], "Wajib", int((rf.prioritas == "Wajib").sum()), f"{fmt(rf[rf.prioritas == 'Wajib'].demand_kg.sum() / 1000)} ton")
    kpi_card(c[2], "Opsional", int((rf.prioritas == "Opsional").sum()), f"{fmt(rf[rf.prioritas == 'Opsional'].demand_kg.sum() / 1000)} ton")
    days = sum(len(w) for w in weeks)
    kpi_card(c[3], "Kapasitas armada teoritis", f"{fmt(3 * 2 * days * 1000 / 1000, 0)} ton", "3 unit × 2 trip × 1 ton × hari kerja")
    g1, g2 = st.columns(2)
    g1.plotly_chart(px.histogram(bsu, x="frekuensi", color="prioritas", color_discrete_map=PRI_COLORS,
                                 title="Jumlah BSU per frekuensi", category_orders={"frekuensi": FREKUENSI})
                    .update_layout(height=320, bargap=0.2), use_container_width=True)
    hari_cnt = pd.Series([HARI[h] for hs in bsu.hari for h in hs]).value_counts().reindex(HARI[:6])
    g2.plotly_chart(px.bar(x=hari_cnt.index, y=hari_cnt.values, title="BSU yang boleh dijemput per hari",
                           color_discrete_sequence=["#1f8a4c"]).update_layout(height=320, xaxis_title=None,
                                                                             yaxis_title="BSU"),
                    use_container_width=True)
    st.plotly_chart(px.histogram(bsu, x="demand_kg", nbins=40, title="Distribusi estimasi demand per kunjungan (kg)",
                                 color_discrete_sequence=["#1f77b4"]).update_layout(height=280),
                    use_container_width=True)
