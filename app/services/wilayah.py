"""Penentuan wilayah administrasi (kab/kota + kecamatan) tiap BSU dari koordinatnya.

Batas wilayah: BPS 2020 via HDX (CC BY-IGO), lihat tools/build_wilayah.py.
Titik-dalam-poligon dihitung dengan numpy (ray casting), tanpa dependensi GIS tambahan.
"""
import json
import os
from functools import lru_cache

import numpy as np

WILAYAH = ["Kota Bandung", "Kab. Bandung", "Kab. Bandung Barat", "Kota Cimahi"]
LUAR = "Luar Bandung Raya"
WARNA = {"Kota Bandung": "#15803D", "Kab. Bandung": "#2563EB", "Kab. Bandung Barat": "#D97706",
         "Kota Cimahi": "#9333EA", LUAR: "#64748B"}
_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "kecamatan.json")


@lru_cache(maxsize=1)
def _polys():
    data = json.load(open(_PATH, encoding="utf-8"))["kecamatan"]
    out = []
    for k in data:
        for r in k["rings"]:
            a = np.asarray(r, dtype=float)
            out.append((k["wil"], k["kec"], a, a[:, 0].min(), a[:, 0].max(), a[:, 1].min(), a[:, 1].max()))
    return out


def _inside(x, y, ring):
    xs, ys = ring[:, 0], ring[:, 1]
    xj, yj = np.roll(xs, 1), np.roll(ys, 1)
    cond = (ys > y) != (yj > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        xint = (xj - xs) * (y - ys) / (yj - ys) + xs
    return bool(np.count_nonzero(cond & (x < xint)) % 2)


@lru_cache(maxsize=8192)
def lokasi(lat, lng):
    """Kembalikan (wilayah, kecamatan). Titik di luar 4 kab/kota -> (LUAR, '')."""
    if lat is None or lng is None:
        return LUAR, ""
    x, y = float(lng), float(lat)
    for wil, kec, ring, x0, x1, y0, y1 in _polys():
        if x0 <= x <= x1 and y0 <= y <= y1 and _inside(x, y, ring):
            return wil, kec
    # Toleransi tepi batas (~300 m) akibat penyederhanaan poligon.
    best, bd = None, 0.003
    for wil, kec, ring, x0, x1, y0, y1 in _polys():
        if x0 - bd <= x <= x1 + bd and y0 - bd <= y <= y1 + bd:
            d = float(np.min(np.hypot(ring[:, 0] - x, ring[:, 1] - y)))
            if d < bd:
                best, bd = (wil, kec), d
    return best or (LUAR, "")


def ringkas(bsu_rows):
    """Hitung jumlah BSU per wilayah dan per kecamatan. bsu_rows: dict dengan lat/lng."""
    per_wil = {w: 0 for w in WILAYAH + [LUAR]}
    per_kec = {}
    for b in bsu_rows:
        w, k = lokasi(b.get("lat"), b.get("lng"))
        per_wil[w] += 1
        if k:
            per_kec[(w, k)] = per_kec.get((w, k), 0) + 1
    return per_wil, per_kec
