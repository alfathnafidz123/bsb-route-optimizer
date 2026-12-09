"""Rekonstruksi rute eksisting (baseline) dari file jadwal driver.

Jadwal driver tidak mencatat jam dan urutan kunjungan, sehingga dipakai asumsi:
  - urutan kunjungan = urutan baris di Excel per (tanggal, armada)
  - jumlah trip = maks(jumlah rit tercatat, ceil(total muatan / kapasitas)); stop dibagi berurutan
    ke tiap trip berdasarkan muatan kumulatif
  - berangkat dari depot pukul jam_mulai, waktu layanan & bongkar sama dengan skenario optimasi
  - demand untuk perbandingan KPI = estimasi demand di master (agar setara dengan hasil optimasi);
    realisasi kg tetap disimpan sebagai informasi
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from .data import BASELINE_FILE, Dataset


def load_baseline(ds: Dataset, p, path: Path = BASELINE_FILE) -> pd.DataFrame:
    j = pd.read_excel(path, sheet_name="JADWAL", header=0).iloc[1:]
    j = j[j["BSU/INSTANSI"].notna() & j["TANGGAL"].notna()].copy()
    j["TANGGAL"] = pd.to_datetime(j["TANGGAL"], errors="coerce")
    j = j[(j.TANGGAL.dt.year == p.tahun) & (j.TANGGAL.dt.month == p.bulan)]

    by_name = {n.upper(): k for k, n in zip(ds.bsu.node, ds.bsu.nama)}
    by_code = {c: k for k, c in zip(ds.bsu.node, ds.bsu.kode) if c not in ("-", "nan", "")}

    def match(row) -> int | None:
        nm = str(row["BSU/INSTANSI"]).strip().upper()
        if nm in by_name:
            return by_name[nm]
        return by_code.get(str(row["kode"]).strip())

    j["node"] = j.apply(match, axis=1)
    j = j[j.node.notna()].copy()
    j["node"] = j.node.astype(int)
    j["realisasi_kg"] = pd.to_numeric(j["REALISASI KG"], errors="coerce")
    est = ds.bsu.set_index("node").demand_kg
    j["demand_kg"] = j.node.map(est)
    rits = j[["Jumlah Rit 1", "Jumlah Rit 2", "Jumlah Rit 3", "Jumlah Rit 4"]].apply(pd.to_numeric, errors="coerce")
    j["rit_tercatat"] = (rits > 0).sum(axis=1)

    pri = ds.bsu.set_index("node").prioritas
    tw0 = ds.bsu.set_index("node").tw_mulai
    tw1 = ds.bsu.set_index("node").tw_selesai
    names = ds.bsu.set_index("node").nama
    tm = np.rint(ds.time_min)
    rows = []
    for (tgl, armada), g in j.groupby(["TANGGAL", "ARMADA"], sort=True):
        g = g.reset_index(drop=True)
        loads = g.demand_kg.clip(upper=p.kapasitas_kg).to_numpy()
        n_trip = max(int(g.rit_tercatat.max() or 1), math.ceil(loads.sum() / p.kapasitas_kg), 1)
        n_trip = min(n_trip, len(g))
        # bagi berurutan: trip baru saat muatan kumulatif melewati kapasitas atau target per trip
        target = loads.sum() / n_trip
        trip_of, t, acc = [], 1, 0.0
        for x in loads:
            if acc > 0 and (acc + x > p.kapasitas_kg or (acc >= target and t < n_trip)):
                t, acc = t + 1, 0.0
            trip_of.append(t)
            acc += x
        g["trip"] = trip_of
        now = float(p.jam_mulai)
        for trip, gt in g.groupby("trip", sort=True):
            prev, load = 0, 0.0
            for u, r in enumerate(gt.itertuples(), start=1):
                arr = now + tm[prev, r.node]
                begin = max(arr, tw0[r.node])
                load += min(r.demand_kg, p.kapasitas_kg)
                rows.append(dict(tanggal=tgl.date().isoformat(), kendaraan=str(armada).strip(),
                                 pengemudi=str(r.DRIVER).strip(), trip=int(trip), urutan=u, node=int(r.node),
                                 nama=names[r.node], rid=-1, prioritas=pri[r.node], demand_kg=float(r.demand_kg),
                                 realisasi_kg=float(r.realisasi_kg) if not np.isnan(r.realisasi_kg) else None,
                                 tiba=round(arr, 1), mulai=round(begin, 1),
                                 selesai=round(begin + p.service_menit, 1), tw_mulai=int(tw0[r.node]),
                                 tw_selesai=int(tw1[r.node]), muatan_kumulatif=round(load, 1),
                                 jarak_dari_sebelumnya_km=round(float(ds.dist_km[prev, r.node]), 2)))
                now, prev = begin + p.service_menit, r.node
            arr = now + tm[prev, 0]
            rows.append(dict(tanggal=tgl.date().isoformat(), kendaraan=str(armada).strip(), pengemudi="",
                             trip=int(trip), urutan=len(gt) + 1, node=0, nama="DEPOT", rid=None, prioritas="Depot",
                             demand_kg=0.0, realisasi_kg=None, tiba=round(arr, 1), mulai=round(arr, 1),
                             selesai=round(arr + p.bongkar_menit, 1), tw_mulai=p.jam_mulai,
                             tw_selesai=p.jam_selesai, muatan_kumulatif=round(load, 1),
                             jarak_dari_sebelumnya_km=round(float(ds.dist_km[prev, 0]), 2)))
            now = arr + p.bongkar_menit
    return pd.DataFrame(rows)
