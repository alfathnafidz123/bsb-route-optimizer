"""8 KPI penelitian + verifikasi kelayakan. Dipakai sama persis untuk baseline dan hasil optimasi."""
from __future__ import annotations

import pandas as pd

from .data import Dataset

KPI_LABEL = {
    "total_jarak_km": ("Total jarak tempuh", "km", "turun"),
    "total_waktu_jam": ("Total waktu operasional", "jam", "turun"),
    "jumlah_trip": ("Jumlah trip", "trip", "info"),
    "utilisasi_pct": ("Utilisasi kapasitas", "%", "naik"),
    "layanan_wajib_pct": ("Layanan wajib terpenuhi", "%", "naik"),
    "layanan_opsional_titik": ("Layanan opsional terlayani", "kunjungan", "naik"),
    "kepatuhan_tw_pct": ("Kepatuhan time window", "%", "naik"),
    "sampah_terangkut_kg": ("Sampah terangkut (estimasi)", "kg", "naik"),
}


EXTRA_LABEL = {
    "kunjungan": ("Jumlah kunjungan", "kunjungan", "naik"),
    "km_per_ton": ("Jarak per ton sampah", "km/ton", "turun"),
    "menit_per_kunjungan": ("Waktu per kunjungan", "menit", "turun"),
    "titik_per_trip": ("Titik per trip", "titik", "naik"),
    "trip_lewat_jam_operasional": ("Trip melewati jam operasional", "trip", "turun"),
}


def trips_table(stops: pd.DataFrame, ds: Dataset, kapasitas: float) -> pd.DataFrame:
    rows = []
    for (tgl, kend, trip), g in stops.groupby(["tanggal", "kendaraan", "trip"], sort=True):
        g = g.sort_values("urutan")
        cust = g[g.node > 0]
        if cust.empty:
            continue
        first = cust.iloc[0]
        berangkat = first.tiba - ds.time_min[0, int(first.node)]
        kembali = g[g.node == 0].tiba.max()
        rows.append(dict(tanggal=tgl, kendaraan=kend, trip=int(trip), titik=len(cust),
                         muatan_kg=round(cust.demand_kg.sum(), 1),
                         utilisasi_pct=round(100 * min(cust.demand_kg.sum(), kapasitas) / kapasitas, 1),
                         jarak_km=round(g.jarak_dari_sebelumnya_km.sum(), 2),
                         berangkat=round(berangkat, 1), kembali=round(kembali, 1),
                         durasi_menit=round(kembali - berangkat, 1)))
    return pd.DataFrame(rows)


def served_counts(stops: pd.DataFrame, requests: pd.DataFrame) -> dict:
    """Kunjungan terlayani dihitung per BSU: min(jumlah kunjungan, jumlah kebutuhan kunjungan)."""
    need = requests[requests.bagian == 1].groupby("node").agg(n=("rid", "size"), pri=("prioritas", "first"))
    visits = stops[stops.node > 0].drop_duplicates(["node", "tanggal"]).groupby("node").size()
    need["v"] = visits.reindex(need.index).fillna(0)
    need["served"] = need[["n", "v"]].min(axis=1)
    w, o = need[need.pri == "Wajib"], need[need.pri == "Opsional"]
    return {"wajib_total": int(w.n.sum()), "wajib_terlayani": int(w.served.sum()),
            "opsional_total": int(o.n.sum()), "opsional_terlayani": int(o.served.sum())}


def compute_kpi(stops: pd.DataFrame, requests: pd.DataFrame, ds: Dataset, p) -> dict:
    cust = stops[stops.node > 0]
    trips = trips_table(stops, ds, p.kapasitas_kg)
    sc = served_counts(stops, requests)
    tw_ok = (cust.mulai <= cust.tw_selesai + 0.01).mean() if len(cust) else 0
    return {
        "total_jarak_km": round(stops.jarak_dari_sebelumnya_km.sum(), 1),
        "total_waktu_jam": round(trips.durasi_menit.sum() / 60, 1) if len(trips) else 0,
        "jumlah_trip": int(len(trips)),
        "utilisasi_pct": round(trips.utilisasi_pct.mean(), 1) if len(trips) else 0,
        "layanan_wajib_pct": round(100 * sc["wajib_terlayani"] / max(sc["wajib_total"], 1), 1),
        "layanan_opsional_titik": sc["opsional_terlayani"],
        "kepatuhan_tw_pct": round(100 * tw_ok, 1),
        "sampah_terangkut_kg": round(cust.demand_kg.sum(), 1),
        # indikator tambahan
        "kunjungan": int(len(cust.drop_duplicates(["node", "tanggal"]))),
        "hari_kendaraan": int(stops.groupby(["tanggal", "kendaraan"]).ngroups),
        "km_per_ton": round(stops.jarak_dari_sebelumnya_km.sum() / max(cust.demand_kg.sum() / 1000, 1e-9), 2),
        "menit_per_kunjungan": round(trips.durasi_menit.sum() / max(len(cust), 1), 1) if len(trips) else 0,
        "titik_per_trip": round(len(cust) / max(len(trips), 1), 2),
        "trip_lewat_jam_operasional": int((trips.kembali > p.jam_selesai + 0.01).sum()) if len(trips) else 0,
        **sc,
    }


def compare(base: dict, opt: dict, labels: dict = KPI_LABEL) -> pd.DataFrame:
    rows = []
    for k, (label, unit, arah) in labels.items():
        b, o = base[k], opt[k]
        diff = o - b
        pct = (diff / b * 100) if b else None
        better = None if arah == "info" else (diff < 0 if arah == "turun" else diff > 0)
        rows.append(dict(KPI=label, Satuan=unit, Eksisting=b, Optimasi=o, Selisih=round(diff, 1),
                         **{"Perubahan (%)": None if pct is None else round(pct, 1)},
                         Arah=arah, Membaik=better, key=k))
    return pd.DataFrame(rows)


def verify(stops: pd.DataFrame, requests: pd.DataFrame, p) -> pd.DataFrame:
    """Pemeriksaan kelayakan independen dari solver."""
    cust = stops[stops.node > 0]
    load = cust.groupby(["tanggal", "kendaraan", "trip"]).demand_kg.sum()
    back = stops[stops.node == 0].groupby(["tanggal", "kendaraan", "trip"]).tiba.max()
    trips_per_day = stops.groupby(["tanggal", "kendaraan"]).trip.max()
    req = requests.set_index("rid")
    served = cust[cust.rid.notna() & (cust.rid >= 0)]
    date_ok = served.apply(lambda r: req.loc[int(r.rid), "tanggal_awal"] <= r.tanggal <= req.loc[int(r.rid), "tanggal_akhir"], axis=1) \
        if len(served) else pd.Series(dtype=bool)
    wajib_drop = requests[(requests.prioritas == "Wajib") & (~requests.terlayani)]
    checks = [
        ("Muatan per trip ≤ kapasitas", int((load > p.kapasitas_kg + 0.01).sum()), len(load)),
        ("Mulai layanan dalam time window", int((cust.mulai > cust.tw_selesai + 0.01).sum()), len(cust)),
        ("Kembali ke depot ≤ jam operasional", int((back > p.jam_selesai + 0.01).sum()), len(back)),
        (f"Trip per kendaraan per hari ≤ {p.maks_trip}", int((trips_per_day > p.maks_trip).sum()), len(trips_per_day)),
        ("Tanggal kunjungan sesuai jendela jadwal", int((~date_ok).sum()) if len(date_ok) else 0, len(served)),
        ("Request wajib tidak terlayani (kapasitas armada kurang)", len(wajib_drop), int((requests.prioritas == "Wajib").sum())),
    ]
    return pd.DataFrame(checks, columns=["Pemeriksaan", "Pelanggaran", "Jumlah diperiksa"])
