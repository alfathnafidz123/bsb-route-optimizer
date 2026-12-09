"""Simulasi jadwal dan 8 KPI. Fungsi yang sama dipakai untuk kondisi eksisting dan hasil optimasi."""
from collections import OrderedDict, defaultdict

from .traffic import factor_at


def simulate_vehicle_day(trips, KM, MN, pos, tw, p):
    """trips: list trip; trip = list (node_id, kg). Kembalikan statistik + jadwal per stop."""
    t = p["jam_mulai"]
    prof = p.get("lalin")  # profil jam sibuk (None = matriks apa adanya)

    def tt(a, b, now):
        return MN[a, b] * (factor_at(now, prof) if prof else 1.0)
    out_trips, stops = [], []
    tot = dict(km=0.0, travel=0.0, serv=0.0, wait=0.0, ok=0, n=0)
    first = True
    for trip in trips:
        if not trip:
            continue
        if not first:
            t += p["bongkar"]
        first = False
        dep = t
        prev = pos[0]
        km = 0.0
        load = 0.0
        for k, (node, kg) in enumerate(trip, 1):
            j = pos[node]
            km += KM[prev, j]
            d = tt(prev, j, t)
            t += d
            tot["travel"] += d
            a, b = tw.get(node, (p["jam_mulai"], p["jam_selesai"]))
            if t < a:
                tot["wait"] += a - t
                t = a
            ok = t <= b
            tot["ok"] += ok
            tot["n"] += 1
            stops.append(dict(node=node, kg=kg, tiba=t, ok=ok, urutan=k, trip=len(out_trips) + 1))
            sv = p.get("svc", {}).get(node, p["layanan"])
            t += sv
            tot["serv"] += sv
            load += kg
            prev = j
        km += KM[prev, pos[0]]
        d = tt(prev, pos[0], t)
        t += d
        tot["travel"] += d
        tot["km"] += km
        out_trips.append(dict(berangkat=dep, kembali=t, km=km, kg=load, n=len(trip)))
    return tot, out_trips, stops


def split_by_capacity(seq, cap):
    """Eksisting: urutan baris dipotong menjadi trip baru saat muatan melewati kapasitas."""
    trips, load = [[]], 0.0
    for node, kg in seq:
        while kg > cap:
            if trips[-1]:
                trips.append([])
            trips[-1].append((node, cap))
            trips.append([])
            kg -= cap
            load = 0.0
        if load + kg > cap and trips[-1]:
            trips.append([])
            load = 0.0
        trips[-1].append((node, kg))
        load += kg
    return [t for t in trips if t]


def evaluate(plans, KM, MN, pos, tw, p, cap):
    """plans: {(tanggal, kendaraan): [trip, ...]} → KPI total + per hari + jadwal."""
    per_day = defaultdict(lambda: dict(km=0.0, trip=0, n=0, kg=0.0, jam=0.0))
    agg = dict(km=0.0, jam=0.0, trip=0, loads=[], ok=0, n=0, kg=0.0)
    sched = OrderedDict()
    for (tgl, veh), trips in sorted(plans.items()):
        tot, tr, stops = simulate_vehicle_day(trips, KM, MN, pos, tw, p)
        jam = (tot["travel"] + tot["serv"] + tot["wait"]) / 60
        agg["km"] += tot["km"]
        agg["jam"] += jam
        agg["trip"] += len(tr)
        agg["loads"] += [x["kg"] for x in tr]
        agg["ok"] += tot["ok"]
        agg["n"] += tot["n"]
        agg["kg"] += sum(x["kg"] for x in tr)
        d = per_day[tgl]
        d["km"] += tot["km"]
        d["trip"] += len(tr)
        d["n"] += tot["n"]
        d["kg"] += sum(x["kg"] for x in tr)
        d["jam"] += jam
        sched[(tgl, veh)] = dict(trips=tr, stops=stops, km=tot["km"])
    util = (sum(agg["loads"]) / len(agg["loads"]) / cap * 100) if agg["loads"] else 0
    return dict(km=agg["km"], jam=agg["jam"], trip=agg["trip"], util=util,
                tw=(agg["ok"] / agg["n"] * 100) if agg["n"] else 0, n=agg["n"], kg=agg["kg"],
                per_day=dict(per_day), sched=sched)
