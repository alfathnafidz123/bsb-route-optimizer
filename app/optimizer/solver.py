"""Periodic Multi-Trip CVRPTW berbasis prioritas dengan Google OR-Tools + Guided Local Search.

Modul ini murni Python (tanpa Flask/DB) sehingga bisa dipakai juga dari notebook untuk eksperimen tesis.

Representasi:
- Node 0 = depot; node lain = satu kunjungan (service request).
- Kendaraan virtual = (hari, kendaraan, trip). Trip ke-k+1 dimulai setelah trip ke-k kembali ke depot + waktu bongkar.
- Kunjungan wajib: disjunction dengan penalti sangat besar (praktis selalu dilayani; bila tidak mungkin, dilaporkan).
- Kunjungan opsional: disjunction dengan penalti sebanding demand.
"""
import time
from dataclasses import dataclass, field

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

PENALTI_WAJIB = 10_000_000  # dalam meter-ekuivalen


@dataclass
class Visit:
    node: int                 # Node ID BSU
    kg: float
    tw: tuple                 # (menit_buka, menit_tutup)
    wajib: bool = True
    days: list = field(default_factory=list)   # indeks hari yang diizinkan (kosong = semua)
    penalty: int = 0          # untuk opsional (meter-ekuivalen)
    tag: str = ""
    service: float = None     # waktu pelayanan (menit) di titik ini; None = Params.layanan


@dataclass
class Vehicle:
    nopol: str
    kapasitas: int = 1000
    maks_trip: int = 2


@dataclass
class Params:
    jam_mulai: int = 480
    jam_selesai: int = 1020
    layanan: int = 15
    bongkar: int = 30
    time_limit: int = 30
    biaya_trip: int = 3000    # meter-ekuivalen per trip yang dipakai
    first_solution: str = "PARALLEL_CHEAPEST_INSERTION"


def solve(visits, n_days, vehicles, KM, MN, pos, p: Params, on_solution=None):
    """KM/MN: matriks numpy berindeks pos[node_id]. Mengembalikan dict hasil."""
    t0 = time.time()
    depot = pos[0]
    idx_nodes = [depot] + [pos[v.node] for v in visits]
    n = len(idx_nodes)
    dist = [[int(round(KM[a, b] * 1000)) for b in idx_nodes] for a in idx_nodes]
    tmat = [[int(round(MN[a, b])) for b in idx_nodes] for a in idx_nodes]
    serv = [0] + [int(round(v.service)) if v.service is not None else p.layanan for v in visits]
    dem = [0] + [int(round(v.kg)) for v in visits]

    vv = []  # (hari, idx_kendaraan, trip)
    for d in range(n_days):
        for k, veh in enumerate(vehicles):
            for t in range(veh.maks_trip):
                vv.append((d, k, t))
    V = len(vv)
    if V == 0 or not visits:
        return {"routes": [], "unserved": list(range(len(visits))), "objective": 0, "status": "kosong",
                "durasi": time.time() - t0}

    mgr = pywrapcp.RoutingIndexManager(n, V, 0)
    rt = pywrapcp.RoutingModel(mgr)

    # Matriks/vektor native (lebih cepat daripada callback Python)
    dist_cb = rt.RegisterTransitMatrix(dist)
    rt.SetArcCostEvaluatorOfAllVehicles(dist_cb)
    q_cb = rt.RegisterUnaryTransitVector(dem)
    rt.AddDimensionWithVehicleCapacity(q_cb, 0, [vehicles[k].kapasitas for _, k, _ in vv], True, "Capacity")

    t_cb = rt.RegisterTransitMatrix([[tmat[a][b] + serv[a] for b in range(n)] for a in range(n)])
    rt.AddDimension(t_cb, 24 * 60, 24 * 60, False, "Time")
    T = rt.GetDimensionOrDie("Time")

    by_day = {}
    for vid, (d, k, t) in enumerate(vv):
        by_day.setdefault(d, []).append(vid)

    for i, v in enumerate(visits, start=1):
        idx = mgr.NodeToIndex(i)
        lo, hi = max(v.tw[0], p.jam_mulai), min(v.tw[1], p.jam_selesai)
        if lo > hi:
            lo, hi = v.tw
        T.CumulVar(idx).SetRange(lo, hi)
        days = v.days or list(range(n_days))
        allowed = [vid for d in days for vid in by_day.get(d, [])]
        rt.VehicleVar(idx).SetValues([-1] + allowed)
        rt.AddDisjunction([idx], PENALTI_WAJIB if v.wajib else max(1, int(v.penalty)))

    solver = rt.solver()
    for vid, (d, k, t) in enumerate(vv):
        T.CumulVar(rt.Start(vid)).SetRange(p.jam_mulai, p.jam_selesai)
        T.CumulVar(rt.End(vid)).SetRange(p.jam_mulai, p.jam_selesai)
        rt.SetFixedCostOfVehicle(p.biaya_trip, vid)
        if t > 0:
            solver.Add(T.CumulVar(rt.Start(vid)) >= T.CumulVar(rt.End(vid - 1)) + p.bongkar)
        rt.AddVariableMinimizedByFinalizer(T.CumulVar(rt.Start(vid)))

    if on_solution:
        rt.AddAtSolutionCallback(lambda: on_solution(rt.CostVar().Max()))

    def params(strategy):
        sp = pywrapcp.DefaultRoutingSearchParameters()
        sp.first_solution_strategy = getattr(routing_enums_pb2.FirstSolutionStrategy, strategy)
        sp.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
        sp.time_limit.seconds = max(1, int(p.time_limit))
        return sp

    sol = rt.SolveWithParameters(params(p.first_solution))
    fallback = False
    if p.first_solution != "PARALLEL_CHEAPEST_INSERTION":
        # PATH_CHEAPEST_ARC sering gagal membentuk solusi awal saat kunjungan dibatasi hari tertentu
        # (semua node terbuang). Bila begitu, ulangi dengan strategi penyisipan paralel.
        empty = sol is None or all(rt.IsEnd(sol.Value(rt.NextVar(rt.Start(v)))) for v in range(V))
        if empty:
            fallback = True
            sol = rt.SolveWithParameters(params("PARALLEL_CHEAPEST_INSERTION"))
    if sol is None:
        return {"routes": [], "unserved": list(range(len(visits))), "objective": None, "status": "tidak ditemukan",
                "durasi": time.time() - t0}

    routes, served = [], set()
    for vid, (d, k, t) in enumerate(vv):
        seq = []
        idx = sol.Value(rt.NextVar(rt.Start(vid)))
        while not rt.IsEnd(idx):
            node = mgr.IndexToNode(idx)
            seq.append(node - 1)
            served.add(node - 1)
            idx = sol.Value(rt.NextVar(idx))
        if seq:
            routes.append({"day": d, "vehicle": k, "trip": t, "visits": seq,
                           "start": sol.Value(T.CumulVar(rt.Start(vid)))})
    unserved = [i for i in range(len(visits)) if i not in served]
    return {"routes": routes, "unserved": unserved, "objective": sol.ObjectiveValue(), "status": "feasible",
            "durasi": time.time() - t0, "fallback": fallback}
