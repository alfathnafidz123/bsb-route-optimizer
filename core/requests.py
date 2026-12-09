"""Pembangkitan service request bulanan dari data master (bagian 'Periodic')."""
from __future__ import annotations

import calendar
import math
from dataclasses import dataclass, field
from datetime import date, timedelta

import pandas as pd

from .data import Dataset


@dataclass
class Request:
    rid: int
    node: int
    nama: str
    demand: float            # kg
    prioritas: str           # 'Wajib' / 'Opsional'
    allowed_dates: list[date]
    tw: tuple[int, int]      # menit sejak 00:00
    kunjungan_ke: int = 1
    bagian: int = 1          # >1 bila demand dipecah karena melebihi kapasitas
    served: bool = False
    meta: dict = field(default_factory=dict)


def working_days(year: int, month: int, hari_kerja=(0, 1, 2, 3, 4, 5)) -> list[date]:
    last = calendar.monthrange(year, month)[1]
    return [date(year, month, d) for d in range(1, last + 1) if date(year, month, d).weekday() in hari_kerja]


def month_weeks(days: list[date]) -> list[list[date]]:
    """Kelompokkan hari kerja per minggu kalender (Senin-Sabtu)."""
    weeks: dict[date, list[date]] = {}
    for d in days:
        weeks.setdefault(d - timedelta(days=d.weekday()), []).append(d)
    return [weeks[k] for k in sorted(weeks)]


def _windows(freq: str, weeks: list[list[date]]) -> list[list[date]]:
    """Jendela tanggal untuk tiap kunjungan dalam satu bulan.

    Mingguan  : satu jendela per minggu kalender
    2/3 Mingguan: hari kerja dibagi rata menjadi round(hari / (6 x periode)) jendela
    Bulanan   : satu jendela sepanjang bulan
    """
    days = [d for w in weeks for d in w]
    if freq == "Mingguan":
        return [list(w) for w in weeks]
    period = {"2 Mingguan": 2, "3 Mingguan": 3}.get(freq)
    if period:
        k = max(1, round(len(days) / (6 * period)))
        size = math.ceil(len(days) / k)
        return [days[i:i + size] for i in range(0, len(days), size)]
    return [days]


def generate_requests(ds: Dataset, year: int, month: int, capacity: float = 1000.0,
                      hari_kerja=(0, 1, 2, 3, 4, 5)) -> tuple[list[Request], list[list[date]]]:
    days = working_days(year, month, hari_kerja)
    weeks = month_weeks(days)
    reqs: list[Request] = []
    rid = 0
    for r in ds.bsu.itertuples():
        if r.node == 0 or not bool(r.aktif):
            continue
        hari = [h for h in r.hari if h in hari_kerja] or list(hari_kerja)
        if r.minggu_ke is not None and not pd.isna(r.minggu_ke):
            wins = [list(weeks[min(int(r.minggu_ke), len(weeks)) - 1])]
        else:
            wins = _windows(r.frekuensi, weeks)

        visits: list[list[date]] = []
        for win in wins:
            win_days = [d for d in win if d.weekday() in hari]
            if not win_days:  # jendela tidak memuat hari yang diizinkan -> pakai seluruh jendela
                win_days = list(win)
            if r.kunjungan_per_minggu > 1 and r.frekuensi == "Mingguan":
                # BSU terjadwal beberapa hari tetap per minggu -> satu request per hari
                visits.extend([[d] for d in win_days])
            else:
                visits.append(win_days)

        tw = (int(r.tw_mulai), int(r.tw_selesai))
        n_split = max(1, math.ceil(float(r.demand_kg) / capacity))
        for k, allowed in enumerate(visits, start=1):
            for part in range(1, n_split + 1):
                dem = min(capacity, float(r.demand_kg) - capacity * (part - 1))
                reqs.append(Request(rid, int(r.node), r.nama, round(dem, 1), r.prioritas,
                                    sorted(allowed), tw, k, part))
                rid += 1
    return reqs, weeks


def requests_frame(reqs: list[Request]) -> pd.DataFrame:
    return pd.DataFrame([{
        "rid": q.rid, "node": q.node, "nama": q.nama, "demand_kg": q.demand, "prioritas": q.prioritas,
        "kunjungan_ke": q.kunjungan_ke, "bagian": q.bagian,
        "tanggal_awal": q.allowed_dates[0] if q.allowed_dates else None,
        "tanggal_akhir": q.allowed_dates[-1] if q.allowed_dates else None,
        "jumlah_hari_diizinkan": len(q.allowed_dates), "tw_mulai": q.tw[0], "tw_selesai": q.tw[1],
        "terlayani": q.served,
    } for q in reqs])
