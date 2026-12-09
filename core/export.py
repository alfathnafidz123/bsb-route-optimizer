"""Ekspor rekap ke Excel."""
from __future__ import annotations

import io

import pandas as pd

from .kpi import compare, trips_table, verify, KPI_LABEL, EXTRA_LABEL
from .ui import menit_ke_jam


def jadwal_driver(stops: pd.DataFrame, ds) -> pd.DataFrame:
    info = ds.bsu.set_index("node")[["kode", "kontak", "alamat"]]
    s = stops[stops.node > 0].sort_values(["tanggal", "kendaraan", "trip", "urutan"]).copy()
    s = s.join(info, on="node")
    return pd.DataFrame({
        "Tanggal": s.tanggal, "Kendaraan": s.kendaraan, "Trip": s.trip, "Urutan": s.urutan,
        "Nama BSU": s.nama, "Kode": s.kode, "Kontak": s.kontak, "Link Maps": s.alamat,
        "Prioritas": s.prioritas, "Estimasi (kg)": s.demand_kg,
        "Time window": s.tw_mulai.map(menit_ke_jam) + "–" + s.tw_selesai.map(menit_ke_jam),
        "Estimasi tiba": s.tiba.map(menit_ke_jam), "Mulai layanan": s.mulai.map(menit_ke_jam),
        "Muatan kumulatif (kg)": s.muatan_kumulatif, "Jarak dari titik sebelumnya (km)": s.jarak_dari_sebelumnya_km,
    })


def rekap_excel(res: dict, base: pd.DataFrame, kpis: dict, ds, p) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        rows = []
        for labels in (KPI_LABEL, EXTRA_LABEL):
            for k, (lab, unit, arah) in labels.items():
                rows.append({"Indikator": lab, "Satuan": unit, **{s: v[k] for s, v in kpis.items() if v}})
        pd.DataFrame(rows).to_excel(xw, sheet_name="Ringkasan KPI", index=False)
        jadwal_driver(res["stops_df"], ds).to_excel(xw, sheet_name="Jadwal Optimasi", index=False)
        t = trips_table(res["stops_df"], ds, p.kapasitas_kg)
        t.assign(berangkat=t.berangkat.map(menit_ke_jam), kembali=t.kembali.map(menit_ke_jam)) \
            .to_excel(xw, sheet_name="Rekap Trip Optimasi", index=False)
        rq = res["requests_df"]
        rq[~rq.terlayani].to_excel(xw, sheet_name="Request Tidak Terlayani", index=False)
        verify(res["stops_df"], rq, p).to_excel(xw, sheet_name="Verifikasi Kelayakan", index=False)
        if base is not None and len(base):
            tb = trips_table(base, ds, p.kapasitas_kg)
            tb.assign(berangkat=tb.berangkat.map(menit_ke_jam), kembali=tb.kembali.map(menit_ke_jam)) \
                .to_excel(xw, sheet_name="Rekap Trip Eksisting", index=False)
        if "rute_ulang" in res:
            jadwal_driver(res["rute_ulang"]["stops_df"], ds).to_excel(xw, sheet_name="Jadwal Rute Ulang", index=False)
        pd.DataFrame([{"Parameter": k, "Nilai": str(v)} for k, v in res["params"].items()]) \
            .to_excel(xw, sheet_name="Parameter", index=False)
        for ws in xw.book.worksheets:
            for col in ws.columns:
                width = max(len(str(c.value or "")) for c in col[:200])
                ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 45)
            ws.freeze_panes = "A2"
    return buf.getvalue()
