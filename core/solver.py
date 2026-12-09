"""Solver Periodic Multi-Trip CVRPTW berbasis prioritas (Google OR-Tools + Guided Local Search).

Strategi: rolling horizon mingguan.
  - Setiap minggu dibuat satu RoutingModel.
  - Kendaraan virtual = hari x kendaraan x trip.
  - Request yang belum terlayani dan masih punya tanggal diizinkan di minggu berikutnya boleh
    ditunda (penalti sedang). Pada kesempatan terakhir, request wajib diberi penalti sangat besar
    (praktis hard constraint), request opsional diberi penalti sebanding demand.
"""
from __future__ import annotations

import math
import time
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Callable

import numpy as np
from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from .data import Dataset
from .requests import Request, generate_requests


@dataclass
class Params:
    tahun: int = 2026
    bulan: int = 9
    armada: list[str] = field(default_factory=lambda: ["GRANMAX PUTIH D 8534 ZJ",
                                                       "GRANMAX HITAM D 8418 ZA",
                                                       "GRANMAX PUTIH D 8978 VO"])
    kapasitas_kg: float = 1000.0
    maks_trip: int = 2
    jam_mulai: int = 8 * 60
    jam_selesai: int = 17 * 60
    service_menit: int = 15
    bongkar_menit: int = 30
    biaya_trip_km: float = 5.0          # biaya tetap tiap trip yang dipakai (setara km)
    penalti_tunda_km: float = 40.0      # menunda request ke minggu berikutnya
    penalti_opsional_per_kg: float = 0.15  # km per kg bila request opsional tidak dilayani
    penalti_wajib_km: float = 10000.0   # request wajib di kesempatan terakhir
    time_limit_detik: int = 30          # per minggu
    hari_kerja: tuple = (0, 1, 2, 3, 4, 5)


@dataclass
class Stop:
    tanggal: str
    kendaraan: str
    trip: int
    urutan: int
    node: int
    nama: str
    rid: int | None
    prioritas: str
    demand_kg: float
    tiba: float
    mulai: float
    selesai: float
    tw_mulai: int
    tw_selesai: int
    muatan_kumulatif: float
    jarak_dari_sebelumnya_km: float


SCALE = 100  # biaya dalam satuan 10 meter


def _solve_week(ds: Dataset, p: Params, week_days: list[date], cand: list[Request],
                future_days: set[date]) -> tuple[list[Stop], dict]:
    """Satu RoutingModel per minggu.

    Kendaraan virtual = hari x armada. Multi-trip dimodelkan dengan node 'bongkar' (salinan depot)
    sebanyak (maks_trip - 1) per kendaraan virtual: di node ini muatan dikosongkan (demand = -kapasitas
    dengan slack), sehingga setiap kunjungan ke node bongkar = trip baru.
    """
    vehicles = [(d, k) for d in week_days for k in range(len(p.armada))]
    cap = int(p.kapasitas_kg)
    n_req = len(cand)
    reloads = [(v, r) for v in range(len(vehicles)) for r in range(p.maks_trip - 1)]
    locs = [0] + [q.node for q in cand] + [0] * len(reloads)
    n = len(locs)
    first_reload = 1 + n_req
    L = np.array(locs)
    dist = np.rint(ds.dist_km[np.ix_(L, L)] * SCALE).astype(int)
    service = np.array([0] + [p.service_menit] * n_req + [p.bongkar_menit] * len(reloads))
    tt = np.rint(ds.time_min[np.ix_(L, L)]).astype(int) + service[:, None]
    demand = [0] + [int(math.ceil(q.demand)) for q in cand] + [-cap] * len(reloads)
    dist_l, tt_l = dist.tolist(), tt.tolist()

    mgr = pywrapcp.RoutingIndexManager(n, len(vehicles), 0)
    rt = pywrapcp.RoutingModel(mgr)
    to_node = mgr.IndexToNode

    dist_cb = rt.RegisterTransitCallback(lambda i, j: dist_l[to_node(i)][to_node(j)])
    rt.SetArcCostEvaluatorOfAllVehicles(dist_cb)

    dem_cb = rt.RegisterUnaryTransitCallback(lambda i: demand[to_node(i)])
    rt.AddDimension(dem_cb, cap, cap, True, "Capacity")
    C = rt.GetDimensionOrDie("Capacity")

    time_cb = rt.RegisterTransitCallback(lambda i, j: tt_l[to_node(i)][to_node(j)])
    rt.AddDimension(time_cb, 600, 24 * 60, False, "Time")
    T = rt.GetDimensionOrDie("Time")

    big = int(p.penalti_wajib_km * SCALE)
    for qi, q in enumerate(cand, start=1):
        idx = mgr.NodeToIndex(qi)
        C.SlackVar(idx).SetValue(0)
        lo, hi = max(q.tw[0], p.jam_mulai), min(q.tw[1], p.jam_selesai)
        if hi < lo:
            lo, hi = p.jam_mulai, p.jam_selesai
        T.CumulVar(idx).SetRange(lo, hi)
        days_ok = set(q.allowed_dates) & set(week_days)
        allowed = [i for i, v in enumerate(vehicles) if v[0] in days_ok]
        # -1 = tidak dikunjungi (semua node punya disjunction, sehingga -1 harus diizinkan)
        rt.VehicleVar(idx).SetValues([-1] + allowed)
        last_chance = not (set(q.allowed_dates) & future_days)
        if last_chance:
            pen = big if q.prioritas == "Wajib" else int(q.demand * p.penalti_opsional_per_kg * SCALE)
        else:
            pen = int(p.penalti_tunda_km * SCALE) if q.prioritas == "Wajib" else \
                int(q.demand * p.penalti_opsional_per_kg * SCALE * 0.5)
        rt.AddDisjunction([idx], max(pen, 1))

    for ri, (v, _) in enumerate(reloads):
        idx = mgr.NodeToIndex(first_reload + ri)
        rt.VehicleVar(idx).SetValues([-1, v])
        T.CumulVar(idx).SetRange(p.jam_mulai, p.jam_selesai)
        rt.AddDisjunction([idx], 0)

    for i in range(len(vehicles)):
        T.CumulVar(rt.Start(i)).SetRange(p.jam_mulai, p.jam_selesai)
        T.CumulVar(rt.End(i)).SetRange(p.jam_mulai, p.jam_selesai)
        C.SlackVar(rt.Start(i)).SetValue(0)
        rt.SetFixedCostOfVehicle(int(p.biaya_trip_km * SCALE), i)
        rt.AddVariableMinimizedByFinalizer(T.CumulVar(rt.Start(i)))
        rt.AddVariableMinimizedByFinalizer(T.CumulVar(rt.End(i)))

    sp = pywrapcp.DefaultRoutingSearchParameters()
    sp.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    sp.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    sp.time_limit.seconds = int(p.time_limit_detik)
    t0 = time.time()
    sol = rt.SolveWithParameters(sp)
    info = {"status": rt.status(), "detik": round(time.time() - t0, 1),
            "objektif": sol.ObjectiveValue() / SCALE if sol else None,
            "kandidat": n_req, "kendaraan_virtual": len(vehicles)}
    if sol is None:
        return [], info

    stops: list[Stop] = []
    for i, (d, k) in enumerate(vehicles):
        idx = sol.Value(rt.NextVar(rt.Start(i)))
        trips, cur = [], []
        while not rt.IsEnd(idx):
            node = to_node(idx)
            if node >= first_reload:
                if cur:
                    trips.append(cur)
                cur = []
            else:
                cur.append(node)
            idx = sol.Value(rt.NextVar(idx))
        if cur:
            trips.append(cur)
        now = sol.Min(T.CumulVar(rt.Start(i)))
        for t, seq in enumerate(trips, start=1):
            sched = _schedule(ds, p, d, p.armada[k], t, now, [cand[s - 1] for s in seq])
            stops.extend(sched)
            now = sched[-1].selesai  # selesai bongkar di depot
            for s in seq:
                cand[s - 1].served = True
    return stops, info


def _schedule(ds: Dataset, p: Params, d: date, kendaraan: str, trip: int, start: float,
              reqs: list[Request]) -> list[Stop]:
    """Simulasi waktu satu trip (depot -> stop... -> depot). Stop depot akhir diberi node 0."""
    tm = np.rint(ds.time_min)  # sama dengan pembulatan di solver
    out, now, prev, load = [], float(start), 0, 0.0
    for u, q in enumerate(reqs, start=1):
        arr = now + tm[prev, q.node]
        begin = max(arr, q.tw[0])
        fin = begin + p.service_menit
        load += q.demand
        out.append(Stop(d.isoformat(), kendaraan, trip, u, q.node, q.nama, q.rid, q.prioritas, q.demand,
                        round(arr, 1), round(begin, 1), round(fin, 1), q.tw[0], q.tw[1], round(load, 1),
                        round(float(ds.dist_km[prev, q.node]), 2)))
        now, prev = fin, q.node
    arr = now + tm[prev, 0]
    out.append(Stop(d.isoformat(), kendaraan, trip, len(reqs) + 1, 0, "DEPOT", None, "Depot", 0.0,
                    round(arr, 1), round(arr, 1), round(arr + p.bongkar_menit, 1), p.jam_mulai,
                    p.jam_selesai, round(load, 1), round(float(ds.dist_km[prev, 0]), 2)))
    return out


def optimize_same_visits(ds: Dataset, p: Params, baseline, progress=None) -> dict:
    """Skenario pembanding: kunjungan & tanggal sama persis dengan eksisting, hanya rute yang dioptimasi."""
    from .requests import Request
    reqs: list[Request] = []
    pri = ds.bsu.set_index("node").prioritas
    tw0 = ds.bsu.set_index("node").tw_mulai
    tw1 = ds.bsu.set_index("node").tw_selesai
    cust = baseline[baseline.node > 0]
    i = 0
    for r in cust.itertuples():
        d = date.fromisoformat(r.tanggal)
        n_split = max(1, math.ceil(float(r.demand_kg) / p.kapasitas_kg))
        for part in range(1, n_split + 1):
            dem = min(p.kapasitas_kg, float(r.demand_kg) - p.kapasitas_kg * (part - 1))
            reqs.append(Request(i, int(r.node), r.nama, dem, "Wajib", [d],
                                (int(tw0[r.node]), int(tw1[r.node])), 1, part))
            i += 1
    days = sorted({q.allowed_dates[0] for q in reqs})
    stops, log = [], []
    for k, d in enumerate(days):
        if progress:
            progress(k / len(days), f"Rute ulang {d}")
        cand = [q for q in reqs if q.allowed_dates[0] == d]
        st, info = _solve_week(ds, p, [d], cand, set())
        info.update(tanggal=str(d), terlayani=sum(1 for s in st if s.rid is not None))
        log.append(info)
        stops.extend(st)
    for s_ in stops:
        s_.prioritas = str(pri[s_.node]) if s_.node else "Depot"
    if progress:
        progress(1.0, "Selesai")
    return {"params": {**asdict(p), "hari_kerja": list(p.hari_kerja)},
            "stops": [asdict(s_) for s_ in stops], "log": log}


def optimize(ds: Dataset, p: Params, progress: Callable[[float, str], None] | None = None) -> dict:
    reqs, weeks = generate_requests(ds, p.tahun, p.bulan, p.kapasitas_kg, p.hari_kerja)
    all_stops: list[Stop] = []
    log = []
    for w, wdays in enumerate(weeks):
        if progress:
            progress(w / len(weeks), f"Mengoptimasi minggu ke-{w + 1} dari {len(weeks)}")
        future = {d for ww in weeks[w + 1:] for d in ww}
        cand = [q for q in reqs if not q.served and set(q.allowed_dates) & set(wdays)]
        stops, info = _solve_week(ds, p, wdays, cand, future)
        info.update(minggu=w + 1, tanggal=f"{wdays[0]} s.d. {wdays[-1]}",
                    terlayani=sum(1 for s in stops if s.rid is not None))
        log.append(info)
        all_stops.extend(stops)
    if progress:
        progress(1.0, "Selesai")
    return {
        "params": {**asdict(p), "hari_kerja": list(p.hari_kerja)},
        "stops": [asdict(s) for s in all_stops],
        "requests": [{"rid": q.rid, "node": q.node, "nama": q.nama, "demand_kg": q.demand,
                      "prioritas": q.prioritas, "kunjungan_ke": q.kunjungan_ke, "bagian": q.bagian,
                      "tanggal_awal": q.allowed_dates[0].isoformat(),
                      "tanggal_akhir": q.allowed_dates[-1].isoformat(),
                      "tw_mulai": q.tw[0], "tw_selesai": q.tw[1], "terlayani": q.served} for q in reqs],
        "log": log,
    }
