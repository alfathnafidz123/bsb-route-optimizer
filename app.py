"""Dashboard Sistem Optimasi Rute Bank Sampah Bersinar (Periodic Multi-Trip CVRPTW).

Jalankan:  streamlit run app.py
"""
import streamlit as st

st.set_page_config(page_title="Optimasi Rute · Bank Sampah Bersinar", page_icon="♻", layout="wide")

pages = [
    st.Page("pages/1_command_center.py", title="Command Center & Peta GIS", icon=":material/map:", default=True),
    st.Page("pages/2_master_data.py", title="Master Data & Parameter BSU", icon=":material/database:"),
    st.Page("pages/3_matrix_viewer.py", title="Distance & Time Matrix", icon=":material/grid_on:"),
    st.Page("pages/4_kpi_analytics.py", title="KPI & Performance Analytics", icon=":material/monitoring:"),
    st.Page("pages/5_monitoring_rekap.py", title="Monitoring & Download Rekap", icon=":material/download:"),
]
st.sidebar.markdown("### ♻ Bank Sampah Bersinar\nSistem Optimasi Rute & Jadwal")
nav = st.navigation(pages)
st.sidebar.selectbox("Latar peta", ["carto-positron", "open-street-map", "white-bg"], key="map_style",
                     help="Pilih 'white-bg' bila tidak ada koneksi internet (garis rute & titik tetap tampil).")
nav.run()
