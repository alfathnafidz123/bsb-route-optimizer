"""Pemuatan dan pra-proses data master Bank Sampah Bersinar.

Sumber: data/MASTER_DATA_BANK_SAMPAH_BERSINAR.xlsx
  - Sheet 'Master Data BSU'      : node 0 = depot, node 1..n = BSU
  - Sheet 'Matriks Jarak (KM)'   : matriks jarak n x n
  - Sheet 'Matriks Waktu (Menit)': matriks waktu n x n
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
MASTER_FILE = DATA_DIR / "MASTER_DATA_BANK_SAMPAH_BERSINAR.xlsx"
BASELINE_FILE = DATA_DIR / "JADWAL_DRIVER_SEPT26.xlsx"
OVERRIDE_FILE = DATA_DIR / "parameter_bsu.csv"

HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
HARI_IDX = {h.upper(): i for i, h in enumerate(HARI)}

FREKUENSI = ["Mingguan", "2 Mingguan", "3 Mingguan", "Bulanan"]
PRIORITAS = ["Wajib", "Opsional"]


@dataclass
class Dataset:
    bsu: pd.DataFrame          # satu baris per node (termasuk depot di indeks 0)
    dist_km: np.ndarray        # [n, n]
    time_min: np.ndarray       # [n, n]

    @property
    def n(self) -> int:
        return len(self.bsu)


# ---------------------------------------------------------------- parsing aturan
def parse_hari(text: str) -> list[int]:
    """'Senin, Rabu, Jumat' -> [0, 2, 4]; 'Fleksibel' -> Senin..Sabtu."""
    t = str(text).upper()
    if "FLEKSIBEL" in t or t.strip() in ("", "-", "NAN"):
        return list(range(6))
    if re.search(r"SENIN\s*-\s*SABTU", t):
        return list(range(6))
    days = sorted({i for h, i in HARI_IDX.items() if h in t and i < 6})
    return days or list(range(6))


def parse_jam(text, default: int) -> int:
    """'08:00' -> 480 (menit sejak 00:00)."""
    m = re.match(r"\s*(\d{1,2})[:.](\d{2})", str(text))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else default


def parse_frekuensi(kategori: str, catatan: str, hari: list[int]) -> tuple[str, int, int | None]:
    """Mengembalikan (frekuensi, kunjungan_per_minggu, minggu_ke_tetap)."""
    k, c = str(kategori).upper(), str(catatan).upper()
    m = re.search(r"MINGGU KE\s*(\d)", c)
    if m:
        return "Bulanan", 1, int(m.group(1))

    def detect(t: str) -> str | None:
        if any(s in t for s in ("MINGGUAN", "1X/MINGGU", "SETIAP ", "1 MINGGU SEKALI", "PER 5 HARI")):
            return "Mingguan"
        if "2 MINGGU" in t:
            return "2 Mingguan"
        if "3 MINGGU" in t:
            return "3 Mingguan"
        return None

    f = detect(c) or detect(k)
    if f is None and "TERJADWAL" in k:
        f = "Mingguan"
    if f is None:
        f = "Bulanan"
    # BSU terjadwal dengan beberapa hari tetap -> dijemput setiap hari yang tercantum
    per_week = len(hari) if (f == "Mingguan" and "TERJADWAL" in k and len(hari) < 6) else 1
    return f, per_week, None


def parse_prioritas(kategori: str) -> str:
    k = str(kategori).upper()
    if any(s in k for s in ("KONDISIONAL", "FLEKSIBEL", "LAPAK", "SESUAI PERMINTAAN")):
        return "Opsional"
    return "Wajib"


# ---------------------------------------------------------------- loader
def _matrix(path: Path, sheet: int, n: int) -> np.ndarray:
    df = pd.read_excel(path, sheet_name=sheet, header=2)
    return df.iloc[:n, 2:2 + n].apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float)


def load_dataset(path: Path = MASTER_FILE, override_path: Path = OVERRIDE_FILE) -> Dataset:
    raw = pd.read_excel(path, sheet_name=0, header=2)
    raw = raw[pd.to_numeric(raw["Node ID"], errors="coerce").notna()].copy()
    raw["Node ID"] = raw["Node ID"].astype(int)
    raw = raw.sort_values("Node ID").reset_index(drop=True)
    n = len(raw)

    bsu = pd.DataFrame({
        "node": raw["Node ID"],
        "nama": raw["Nama BSU / Instansi"].astype(str).str.strip(),
        "kode": raw["Kode Customer"].astype(str).str.strip(),
        "alamat": raw["Alamat / Link Google Maps"].astype(str),
        "lat": pd.to_numeric(raw["Latitude"], errors="coerce"),
        "lng": pd.to_numeric(raw["Longitude"], errors="coerce"),
        "kontak": raw["No. Telepon / Kontak"].astype(str),
        "demand_kg": pd.to_numeric(raw["Estimasi Demand / Trip (Kg)"], errors="coerce").fillna(0.0),
        "kategori": raw["Kategori / Frekuensi"].astype(str),
        "hari_teks": raw["Hari Penjemputan"].astype(str),
        "tw_mulai": [parse_jam(x, 480) for x in raw["Jam Mulai"]],
        "tw_selesai": [parse_jam(x, 960) for x in raw["Jam Selesai"]],
        "catatan": raw["Catatan Khusus"].astype(str),
    })
    bsu["hari"] = bsu["hari_teks"].map(parse_hari)
    fr = [parse_frekuensi(k, c, h) for k, c, h in zip(bsu.kategori, bsu.catatan, bsu.hari)]
    bsu["frekuensi"] = [x[0] for x in fr]
    bsu["kunjungan_per_minggu"] = [x[1] for x in fr]
    bsu["minggu_ke"] = [x[2] for x in fr]
    bsu["prioritas"] = bsu["kategori"].map(parse_prioritas)
    bsu["aktif"] = True
    bsu.loc[0, ["prioritas", "frekuensi", "aktif"]] = ["Depot", "-", False]

    # Override parameter dari modul Master Data (bila ada)
    if override_path.exists():
        ov = pd.read_csv(override_path).set_index("node")
        for col in ("frekuensi", "prioritas", "demand_kg", "aktif"):
            if col in ov.columns:
                idx = bsu["node"].isin(ov.index)
                bsu.loc[idx, col] = bsu.loc[idx, "node"].map(ov[col]).values

    dist = _matrix(path, 1, n)
    tmin = _matrix(path, 2, n)
    # Waktu depot -> node yang kosong diisi dari arah sebaliknya (node -> depot)
    tmin = np.where(np.isnan(tmin), tmin.T, tmin)
    # Sisa kosong (bila ada) diestimasi dari jarak dengan kecepatan median
    ok = (dist > 0) & (tmin > 0)
    speed = np.nanmedian(dist[ok] / tmin[ok])
    tmin = np.where(np.isnan(tmin), dist / speed, tmin)
    dist = np.where(np.isnan(dist), dist.T, dist)
    np.fill_diagonal(dist, 0)
    np.fill_diagonal(tmin, 0)
    return Dataset(bsu=bsu, dist_km=dist, time_min=tmin)


def save_overrides(bsu: pd.DataFrame, path: Path = OVERRIDE_FILE) -> None:
    bsu.loc[bsu.node > 0, ["node", "frekuensi", "prioritas", "demand_kg", "aktif"]].to_csv(path, index=False)


def data_quality(ds: Dataset) -> dict:
    b = ds.bsu[ds.bsu.node > 0]
    in_area = b.lat.between(-7.3, -6.6) & b.lng.between(107.2, 108.0)
    return {
        "jumlah_bsu": len(b),
        "koordinat_lengkap": float(b[["lat", "lng"]].notna().all(axis=1).mean()),
        "koordinat_dalam_wilayah": float(in_area.mean()),
        "demand_terisi": float((b.demand_kg > 0).mean()),
        "matriks_lengkap": float(1 - (np.isnan(ds.dist_km).mean() + np.isnan(ds.time_min).mean()) / 2),
        "demand_lebih_kapasitas": int((b.demand_kg > 1000).sum()),
    }
