"""Menyusun instance dari database, menjalankan solver di thread terpisah, dan membaca hasil."""
import calendar
import json
import multiprocessing as mp
import time
import traceback
from collections import defaultdict
from datetime import date, datetime, timedelta

from ..db import connect, settings
from ..optimizer import kpi as K
from ..optimizer import traffic
from ..optimizer.solver import Params, Vehicle, Visit, solve
from . import rules
from .data import load_matrix
from .excel_io import to_min

TIPE = {"periodik": "Perencanaan periodik (dari master BSU)", "reroute": "Rute ulang jadwal eksisting"}
DURASI = {"hari": "1 hari", "minggu": "1 minggu", "bulan": "1 bulan"}


def week_of_month(d):
    return (d.day - 1) // 7 + 1


def period_dates(start, durasi):
    if durasi == "hari":
        return [start]
    if durasi == "minggu":
        w = week_of_month(start)
        return [start.replace(day=dd) for dd in range(1, calendar.monthrange(start.year, start.month)[1] + 1)
                if week_of_month(start.replace(day=dd)) == w]
    last = calendar.monthrange(start.year, start.month)[1]
    return [start.replace(day=dd) for dd in range(1, last + 1)]


def lalin_from_settings(st):
    return traffic.parse(st.get("lalin_profil", "")) if st.get("lalin_aktif", "0") == "1" else []


def sim_params(st):
    return dict(jam_mulai=to_min(st["jam_mulai"]), jam_selesai=to_min(st["jam_selesai"]),
                layanan=int(st["layanan_menit"]), bongkar=int(st["bongkar_menit"]), lalin=lalin_from_settings(st))


def svc_map(con, default):
    """Waktu pelayanan per BSU (kolom master); kosong → nilai default."""
    return {r["node_id"]: (float(r["layanan_menit"]) if r["layanan_menit"] is not None else float(default))
            for r in con.execute("SELECT node_id, layanan_menit FROM bsu")}


def tw_map(con):
    return {r["node_id"]: (to_min(r["jam_mulai"]), to_min(r["jam_selesai"]))
            for r in con.execute("SELECT node_id, jam_mulai, jam_selesai FROM bsu")}


# ------------------------------------------------------------------ ekspansi periodik
def expand_month(bsu_rows, year, month, cap):
    """Daftar kunjungan bulan ini: (row, minggu_ke, kg, wajib). Kunjungan berjendela lebar dibagi rata per minggu."""
    last = calendar.monthrange(year, month)[1]
    n_weeks = week_of_month(date(year, month, last))
    week_days = defaultdict(set)
    for dd in range(1, last + 1):
        d = date(year, month, dd)
        if d.weekday() in rules.WORKDAYS:
            week_days[week_of_month(d)].add(d.weekday())
    items = []
    for r in bsu_rows:
        grp = rules.group(r["kategori"], r["catatan"])
        wins = rules.visits_per_month(grp, n_weeks)
        fw = rules.fixed_week(r["catatan"])
        if fw and fw <= n_weeks:
            wins = [(fw, fw)]
        allowed = rules.allowed_weekdays(r["hari"])
        for w in wins:
            cand = [k for k in range(w[0], w[1] + 1) if set(allowed) & week_days[k]] or list(range(w[0], w[1] + 1))
            items.append((r, cand, allowed))
    # Bagi rata beban (kg) per HARI KERJA: minggu pendek (mis. 2 hari di akhir bulan) mendapat porsi lebih kecil.
    n_days = {k: max(1, len(v)) for k, v in week_days.items()}
    load = defaultdict(float)
    out = []
    for r, cand, allowed in sorted(items, key=lambda x: (len(x[1]), x[0]["node_id"])):
        kg0 = r["demand"] or 0
        wk = min(cand, key=lambda k: ((load[k] + kg0) / n_days.get(k, 1), k))
        load[wk] += kg0
        kg = float(r["demand"] or 0)
        while kg > 0:
            part = min(kg, cap)
            out.append(dict(row=r, week=wk, kg=part, allowed=allowed, wajib=not rules.is_optional(r["kategori"])))
            kg -= part
    return out


# ------------------------------------------------------------------ run
def start_run(app, form):
    db_path = app.config["DATABASE"]
    con = connect(db_path)
    st = settings(con)
    params = {
        "tipe": form.get("tipe", "periodik"),
        "tanggal": form.get("tanggal"),
        "durasi": form.get("durasi", "minggu"),
        "n_armada": int(form.get("n_armada") or 3),
        "kapasitas": int(float(form.get("kapasitas") or 1000)),
        "maks_trip": int(form.get("maks_trip") or 2),
        "layanan": int(form.get("layanan") or st["layanan_menit"]),
        "jam_mulai": form.get("jam_mulai") or st["jam_mulai"],
        "jam_selesai": form.get("jam_selesai") or st["jam_selesai"],
        "time_limit": int(form.get("time_limit") or 30),
        "penalti": float(st.get("penalti_opsional", 200)),
        "bongkar": int(st["bongkar_menit"]),
        "algoritma": "GUIDED_LOCAL_SEARCH",
        "first_solution": form.get("first_solution") or "PARALLEL_CHEAPEST_INSERTION",
        "lalin": lalin_from_settings(st),
    }
    if params["tipe"] == "periodik" and params["durasi"] == "hari":
        params["durasi"] = "minggu"
    nama = form.get("nama") or f"{TIPE[params['tipe']].split(' (')[0]} · {DURASI[params['durasi']]} · {params['tanggal']}"
    cur = con.execute("INSERT INTO run(created, nama, tipe, params, status, progress, message) VALUES (?,?,?,?,?,?,?)",
                      (datetime.now().isoformat(timespec="seconds"), nama, params["tipe"], json.dumps(params),
                       "antre", 0, "Menyiapkan data"))
    run_id = cur.lastrowid
    con.commit()
    con.close()
    # Proses terpisah: solver C++ OR-Tools tidak mengganggu server web (heartbeat gunicorn tetap jalan).
    proc = mp.get_context("spawn").Process(target=_run_safe, args=(db_path, run_id, params), daemon=False)
    proc.start()
    return run_id


def _set(con, run_id, **kw):
    sets = ", ".join(f"{k}=?" for k in kw)
    con.execute(f"UPDATE run SET {sets} WHERE id=?", (*kw.values(), run_id))
    con.commit()


def _run_safe(db_path, run_id, params):
    con = connect(db_path)
    try:
        _run(con, db_path, run_id, params)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        _set(con, run_id, status="gagal", message=f"{type(e).__name__}: {e}")
    finally:
        con.close()


def _run(con, db_path, run_id, prm):
    t0 = time.time()
    _set(con, run_id, status="berjalan", message="Membaca matriks")
    ids, pos, KM, MN, _ = load_matrix(con, db_path)
    vehicles = [Vehicle(r["nopol"], int(prm["kapasitas"]), int(prm["maks_trip"]))
                for r in con.execute("SELECT * FROM kendaraan WHERE status='Aktif' ORDER BY id")][: prm["n_armada"]]
    if not vehicles:
        raise ValueError("Tidak ada kendaraan berstatus Aktif")
    p = Params(jam_mulai=to_min(prm["jam_mulai"]), jam_selesai=to_min(prm["jam_selesai"]),
               layanan=prm["layanan"], bongkar=prm["bongkar"], time_limit=prm["time_limit"],
               first_solution=prm.get("first_solution", "PARALLEL_CHEAPEST_INSERTION"))
    start = date.fromisoformat(prm["tanggal"])
    dates = period_dates(start, prm["durasi"])
    tw = tw_map(con)
    svc = svc_map(con, prm["layanan"])
    # Matriks waktu solver dikali rata-rata faktor jam sibuk selama jam operasional (model tetap statis).
    f_avg = traffic.avg_factor(p.jam_mulai, p.jam_selesai, prm.get("lalin") or [])
    if f_avg != 1.0:
        MN = MN * f_avg
    _set(con, run_id, message=f"Faktor lalu lintas rata-rata ×{f_avg:.2f}")
    jobs = []  # (label, [tanggal], [Visit])
    if prm["tipe"] == "reroute":
        for d in dates:
            rows = con.execute(
                "SELECT b.node_id, COALESCE(b.kg, s.demand) kg FROM baseline b JOIN bsu s ON s.node_id=b.node_id "
                "WHERE b.tanggal=? AND b.node_id IS NOT NULL ORDER BY b.armada, b.urutan", (d.isoformat(),)).fetchall()
            if not rows:
                continue
            vis = []
            for r in rows:
                kg = float(r["kg"] or 0)
                while kg > 0:
                    part = min(kg, prm["kapasitas"])
                    vis.append(Visit(r["node_id"], part, tw[r["node_id"]], True, [0], service=svc[r["node_id"]]))
                    kg -= part
            jobs.append((d.isoformat(), [d], vis))
        if not jobs:
            raise ValueError("Tidak ada data eksisting (jadwal driver) pada periode ini")
    else:
        bsu = [dict(r) for r in con.execute("SELECT * FROM bsu WHERE aktif=1 AND is_depot=0 AND lat IS NOT NULL")]
        months = sorted({(d.year, d.month) for d in dates})
        for (y, m) in months:
            items = expand_month(bsu, y, m, prm["kapasitas"])
            by_week = defaultdict(list)
            for it in items:
                by_week[it["week"]].append(it)
            for wk in sorted(by_week):
                wdates = [d for d in dates if d.year == y and d.month == m and week_of_month(d) == wk
                          and d.weekday() in rules.WORKDAYS]
                if not wdates:
                    continue
                vis = []
                for it in by_week[wk]:
                    days = [i for i, d in enumerate(wdates) if d.weekday() in it["allowed"]] or list(range(len(wdates)))
                    nid = it["row"]["node_id"]
                    vis.append(Visit(nid, it["kg"], tw[nid], it["wajib"], days,
                                     int(it["kg"] * prm["penalti"]), tag=f"{y}-{m:02d} M{wk}", service=svc[nid]))
                jobs.append((f"{y}-{m:02d} minggu ke-{wk}", wdates, vis))
    n_wajib = sum(1 for _, _, v in jobs for x in v if x.wajib)
    n_ops = sum(1 for _, _, v in jobs for x in v if not x.wajib)
    _set(con, run_id, n_wajib=n_wajib, n_opsional=n_ops)
    total_obj = 0
    for k, (label, wdates, vis) in enumerate(jobs):
        _set(con, run_id, progress=k / len(jobs), message=f"Optimasi {label} ({len(vis)} kunjungan)")
        res = solve(vis, len(wdates), vehicles, KM, MN, pos, p)
        total_obj += res["objective"] or 0
        trip_no = defaultdict(int)
        rows = []
        for r in sorted(res["routes"], key=lambda r: (r["day"], r["vehicle"], r["trip"])):
            tgl = wdates[r["day"]].isoformat()
            veh = vehicles[r["vehicle"]].nopol
            trip_no[(tgl, veh)] += 1
            for u, vi in enumerate(r["visits"], 1):
                v = vis[vi]
                rows.append((run_id, tgl, veh, trip_no[(tgl, veh)], u, v.node, v.kg, int(v.wajib)))
        con.executemany("INSERT INTO run_stop VALUES (?,?,?,?,?,?,?,?)", rows)
        con.executemany("INSERT INTO run_unserved VALUES (?,?,?,?,?)",
                        [(run_id, label, vis[i].node, vis[i].kg, int(vis[i].wajib)) for i in res["unserved"]])
        con.commit()
    _set(con, run_id, status="selesai", progress=1, objective=total_obj, durasi=time.time() - t0,
         message=f"Selesai · {len(jobs)} sub-masalah")


# ------------------------------------------------------------------ baca hasil
def plans_from_run(con, run_id):
    plans = defaultdict(list)
    cur_trip = {}
    for r in con.execute("SELECT * FROM run_stop WHERE run_id=? ORDER BY tanggal, kendaraan, trip, urutan", (run_id,)):
        key = (r["tanggal"], r["kendaraan"])
        if cur_trip.get(key) != r["trip"]:
            plans[key].append([])
            cur_trip[key] = r["trip"]
        plans[key][-1].append((r["node_id"], r["kg"]))
    return dict(plans)


def plans_from_baseline(con, dates=None, cap=1000):
    q = ("SELECT b.tanggal, b.armada, b.node_id, COALESCE(b.kg, s.demand) kg FROM baseline b "
         "JOIN bsu s ON s.node_id=b.node_id WHERE b.node_id IS NOT NULL")
    seqs = defaultdict(list)
    for r in con.execute(q + " ORDER BY b.tanggal, b.armada, b.urutan"):
        if dates and r["tanggal"] not in dates:
            continue
        seqs[(r["tanggal"], r["armada"])].append((r["node_id"], float(r["kg"] or 0)))
    return {k: K.split_by_capacity(v, cap) for k, v in seqs.items()}


def evaluate(con, db_path, plans, cap, prm=None):
    """prm: parameter run (jam, layanan, bongkar) agar simulasi sama dengan saat optimasi."""
    ids, pos, KM, MN, _ = load_matrix(con, db_path)
    sp = sim_params(settings(con))
    sp["svc"] = svc_map(con, (prm or {}).get("layanan", sp["layanan"]))
    if prm:
        sp = dict(jam_mulai=to_min(prm["jam_mulai"]), jam_selesai=to_min(prm["jam_selesai"]),
                  layanan=int(prm["layanan"]), bongkar=int(prm["bongkar"]),
                  lalin=[tuple(x) for x in prm.get("lalin", [])], svc=sp["svc"])
    return K.evaluate(plans, KM, MN, pos, tw_map(con), sp, cap)


def run_params(run):
    return json.loads(run["params"]) if run and run["params"] else {}
