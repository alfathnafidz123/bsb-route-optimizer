"""Uji dasar: aturan teks master, solver kecil, dan simulasi KPI."""
import numpy as np

from app.optimizer import kpi as K
from app.optimizer.solver import Params, Vehicle, Visit, solve
from app.services import rules


def test_rules():
    assert rules.allowed_weekdays("Senin, Rabu") == [0, 2]
    assert rules.allowed_weekdays("Senin - Sabtu") == [0, 1, 2, 3, 4, 5]
    assert rules.allowed_weekdays("Fleksibel / Rute Wilayah") == [0, 1, 2, 3, 4, 5]
    assert rules.group("BSU Rutin / Rutin Mingguan (1x/Minggu)") == "Mingguan"
    assert rules.group("Rutin 2 Minggu Sekali") == "2 Minggu"
    assert rules.is_optional("HWS Kondisional / Sesuai Permintaan / Individu Rutin Bulanan")
    assert not rules.is_optional("Rutin Bulanan (1x/Bulan)")
    assert rules.fixed_week("Senin minggu ke 1 | MINGGU KE 1") == 1


def _grid(n):
    rng = np.random.default_rng(1)
    xy = rng.uniform(0, 10, size=(n, 2))
    km = np.sqrt(((xy[:, None] - xy[None]) ** 2).sum(-1))
    return km, km * 3, {i: i for i in range(n)}


def test_solver_capacity_multitrip_and_windows():
    KM, MN, pos = _grid(9)
    visits = [Visit(i, 400, (480, 960), True, [0]) for i in range(1, 9)]
    res = solve(visits, 1, [Vehicle("A", 1000, 3), Vehicle("B", 1000, 3)], KM, MN, pos,
                Params(time_limit=3, layanan=10, bongkar=20))
    assert res["unserved"] == []
    loads = [sum(visits[v].kg for v in r["visits"]) for r in res["routes"]]
    assert max(loads) <= 1000
    assert len(res["routes"]) >= 4  # 3.200 kg butuh minimal 4 trip


def test_allowed_day_respected():
    KM, MN, pos = _grid(5)
    visits = [Visit(i, 100, (480, 960), True, [1]) for i in range(1, 5)]
    res = solve(visits, 3, [Vehicle("A", 1000, 2)], KM, MN, pos, Params(time_limit=2))
    assert all(r["day"] == 1 for r in res["routes"])


def test_simulation_split_and_kpi():
    KM, MN, pos = _grid(4)
    trips = K.split_by_capacity([(1, 600), (2, 600), (3, 300)], 1000)
    assert [sum(k for _, k in t) for t in trips] == [600, 900]
    tw = {i: (480, 960) for i in range(4)}
    p = dict(jam_mulai=480, jam_selesai=1020, layanan=15, bongkar=30)
    ev = K.evaluate({("2026-09-01", "A"): trips}, KM, MN, pos, tw, p, 1000)
    assert ev["trip"] == 2 and ev["n"] == 3 and abs(ev["kg"] - 1500) < 1e-9


def test_traffic_profile():
    from app.optimizer import traffic
    prof = traffic.parse("06:30-09:00=1.35; 16:00-19:00=1,45; salah")
    assert prof == [(390, 540, 1.35), (960, 1140, 1.45)]
    assert traffic.factor_at(400, prof) == 1.35 and traffic.factor_at(600, prof) == 1.0
    assert 1.0 < traffic.avg_factor(480, 1020, prof) < 1.2
    KM, MN, pos = _grid(3)
    tw = {i: (0, 2000) for i in range(3)}
    base = dict(jam_mulai=480, jam_selesai=1020, layanan=0, bongkar=0)
    a = K.evaluate({("d", "A"): [[(1, 10), (2, 10)]]}, KM, MN, pos, tw, base, 1000)
    b = K.evaluate({("d", "A"): [[(1, 10), (2, 10)]]}, KM, MN, pos, tw, dict(base, lalin=[(0, 2000, 2.0)]), 1000)
    assert abs(b["jam"] - 2 * a["jam"]) < 1e-9 and abs(b["km"] - a["km"]) < 1e-9


def test_wilayah_lokasi():
    from app.services import wilayah as W
    assert W.lokasi(-6.9175, 107.6191)[0] == "Kota Bandung"      # Alun-alun Bandung
    assert W.lokasi(-6.9818, 107.6322) == ("Kab. Bandung", "Bojongsoang")  # depot
    assert W.lokasi(-6.8722, 107.5425)[0] == "Kota Cimahi"
    assert W.lokasi(-6.8150, 107.6170)[0] == "Kab. Bandung Barat"  # Lembang
    assert W.lokasi(-6.2, 106.8)[0] == W.LUAR                       # Jakarta
