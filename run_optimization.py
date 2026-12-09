"""Jalankan optimasi dari terminal (tanpa dashboard) dan simpan hasilnya ke folder results/.

Contoh:  python run_optimization.py --tahun 2026 --bulan 9 --time-limit 30
"""
import argparse
import json

from core.baseline import load_baseline
from core.data import load_dataset
from core.solver import Params, optimize, optimize_same_visits
from core.store import save_result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tahun", type=int, default=2026)
    ap.add_argument("--bulan", type=int, default=9)
    ap.add_argument("--time-limit", type=int, default=30, help="detik per minggu")
    ap.add_argument("--maks-trip", type=int, default=2)
    a = ap.parse_args()
    ds = load_dataset()
    p = Params(tahun=a.tahun, bulan=a.bulan, time_limit_detik=a.time_limit, maks_trip=a.maks_trip)
    say = lambda f, m: print(f"[{f:4.0%}] {m}", flush=True)
    res = optimize(ds, p, say)
    base = load_baseline(ds, p)
    if len(base):
        p_day = Params(**{**p.__dict__, "time_limit_detik": max(3, a.time_limit // 6)})
        res["rute_ulang"] = optimize_same_visits(ds, p_day, base, say)
    path = save_result(res)
    print("Tersimpan:", path)


if __name__ == "__main__":
    main()
