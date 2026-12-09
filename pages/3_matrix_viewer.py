"""Modul 3 — Distance & Time Matrix Viewer."""
import numpy as np
import plotly.graph_objects as go
import pandas as pd
import plotly.express as px
import streamlit as st

from core.ui import fit_map, base_map, fmt, get_dataset, header, kpi_card

header("Distance & Time Matrix Viewer")
ds = get_dataset()
b = ds.bsu
label = {int(r.node): f"{r.node} · {r.nama}" for r in b.itertuples()}
D, T = ds.dist_km, ds.time_min
off = ~np.eye(ds.n, dtype=bool)

c = st.columns(5)
kpi_card(c[0], "Ukuran matriks", f"{ds.n} × {ds.n}", f"{ds.n * (ds.n - 1):,} pasangan".replace(",", "."))
kpi_card(c[1], "Jarak rata-rata", f"{fmt(D[off].mean())} km", f"maks {fmt(D[off].max())} km")
kpi_card(c[2], "Waktu rata-rata", f"{fmt(T[off].mean())} mnt", f"maks {fmt(T[off].max())} mnt")
kpi_card(c[3], "Kecepatan median", f"{fmt(np.median(D[off] / np.maximum(T[off], 0.1) * 60))} km/jam", "jarak ÷ waktu")
kpi_card(c[4], "Jarak dari depot", f"{fmt(D[0, 1:].mean())} km", f"rata-rata · maks {fmt(D[0, 1:].max())} km")

tab1, tab2, tab3 = st.tabs(["Cek pasangan node", "Heatmap matriks", "Distribusi & tetangga terdekat"])

with tab1:
    c1, c2 = st.columns(2)
    a = c1.selectbox("Asal", list(label), format_func=label.get, index=0)
    z = c2.selectbox("Tujuan", list(label), format_func=label.get, index=1)
    c = st.columns(4)
    kpi_card(c[0], "Jarak asal → tujuan", f"{fmt(D[a, z], 2)} km", "")
    kpi_card(c[1], "Waktu asal → tujuan", f"{fmt(T[a, z])} menit", "")
    kpi_card(c[2], "Jarak tujuan → asal", f"{fmt(D[z, a], 2)} km", "")
    kpi_card(c[3], "Waktu tujuan → asal", f"{fmt(T[z, a])} menit", "matriks waktu tidak selalu simetris")
    m = base_map(ds, height=420)
    pa, pz = b.loc[b.node == a, ["lat", "lng"]].iloc[0].tolist(), b.loc[b.node == z, ["lat", "lng"]].iloc[0].tolist()
    m.add_trace(go.Scattermap(lat=[pa[0], pz[0]], lon=[pa[1], pz[1]], mode="lines+markers",
                              line=dict(width=4, color="#1f8a4c"), marker=dict(size=14, color=["#1f8a4c", "#d62728"]),
                              hovertext=[label[a], label[z]], hoverinfo="text",
                              name=f"{fmt(D[a, z], 2)} km · {fmt(T[a, z])} menit"))
    st.plotly_chart(fit_map(m), use_container_width=True, config={"scrollZoom": True})
    st.caption("Garis lurus hanya penunjuk; nilai jarak & waktu diambil dari matriks pada data master.")

with tab2:
    c1, c2 = st.columns([1, 3])
    jenis = c1.radio("Matriks", ["Jarak (km)", "Waktu (menit)"])
    pilih = c2.multiselect("Pilih node (maks. 40; kosong = depot + 25 node pertama)", list(label),
                           format_func=label.get, max_selections=40)
    idx = pilih or list(range(26))
    M = (D if jenis.startswith("Jarak") else T)[np.ix_(idx, idx)]
    names = [label[i][:28] for i in idx]
    fig = px.imshow(M, x=names, y=names, color_continuous_scale="YlGn", aspect="auto",
                    labels=dict(color=jenis), text_auto=".1f" if len(idx) <= 15 else False)
    fig.update_layout(height=650, margin=dict(l=10, r=10, t=10, b=10))
    st.plotly_chart(fig, use_container_width=True)
    full = pd.DataFrame(D if jenis.startswith("Jarak") else T, index=[label[i] for i in range(ds.n)],
                        columns=[f"N{i}" for i in range(ds.n)])
    st.download_button(f"Unduh matriks {jenis} lengkap (CSV)", full.to_csv().encode("utf-8"),
                       f"matriks_{'jarak' if jenis.startswith('Jarak') else 'waktu'}.csv", "text/csv")

with tab3:
    c1, c2 = st.columns(2)
    dep = pd.DataFrame({"BSU": b.nama[1:], "jarak_km": D[0, 1:], "waktu_menit": T[0, 1:]})
    c1.plotly_chart(px.histogram(dep, x="jarak_km", nbins=40, title="Sebaran jarak depot → BSU (km)",
                                 color_discrete_sequence=["#1f8a4c"]).update_layout(height=320),
                    use_container_width=True)
    c2.plotly_chart(px.scatter(dep, x="jarak_km", y="waktu_menit", hover_name="BSU", opacity=0.6,
                               title="Jarak vs waktu tempuh dari depot",
                               color_discrete_sequence=["#1f77b4"]).update_layout(height=320),
                    use_container_width=True)
    node = st.selectbox("Tetangga terdekat untuk node", list(label), format_func=label.get, index=1, key="nn")
    order = [i for i in np.argsort(D[node]) if i != node][:10]
    st.dataframe(pd.DataFrame({"Node": order, "Nama": [b.nama[i] for i in order],
                               "Jarak (km)": D[node, order].round(2), "Waktu (menit)": T[node, order].round(1)}),
                 hide_index=True, use_container_width=True)
