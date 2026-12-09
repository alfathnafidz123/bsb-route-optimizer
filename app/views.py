"""Halaman dashboard (5 modul) dan aksi CRUD/impor/ekspor."""
import io
import json
import math
import os
import uuid

import numpy as np
from collections import Counter, defaultdict
from datetime import date

from flask import (Blueprint, Response, abort, current_app, flash, jsonify, redirect, render_template, request,
                   send_file, session, url_for)

from .db import audit, get_db, settings
from .filters import BULAN, hhmm, num
from .optimizer import traffic
from .services import charts, data as D, excel_io, reports, roads, rules, runner, wilayah as W

bp = Blueprint("main", __name__)


# ------------------------------------------------------------------ umum
@bp.app_context_processor
def ctx():
    con = get_db()
    r = con.execute("SELECT MIN(tanggal) a, MAX(tanggal) b FROM baseline").fetchone()
    label = None
    if r and r["a"]:
        a = date.fromisoformat(r["a"])
        label = f"{BULAN[a.month - 1]} {a.year}"
    return dict(data_label=label,
                tile_url=os.environ.get("TILE_URL", "https://tile.openstreetmap.org/{z}/{x}/{y}.png"),
                tile_attr=os.environ.get("TILE_ATTR", "&copy; OpenStreetMap contributors"),
                login_enabled=bool(current_app.config["APP_PASSWORD"]),
                traffic_tiles=url_for("main.traffic_tile", z=0, x=0, y=0).replace("/0/0/0.png", "/{z}/{x}/{y}.png")
                if roads.tomtom_key() else None)


@bp.before_app_request
def guard():
    if not current_app.config["APP_PASSWORD"]:
        return None
    if request.endpoint in ("main.login", "static") or session.get("auth"):
        return None
    return redirect(url_for("main.login", next=request.path))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if (request.form.get("user") == current_app.config["APP_USER"]
                and request.form.get("password") == current_app.config["APP_PASSWORD"]):
            session["auth"] = True
            return redirect(request.args.get("next") or url_for("main.command"))
        flash("Nama pengguna atau kata sandi salah.", "err")
    return render_template("login.html")


@bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("main.login"))


def safe_remove(path):
    """Hapus file sementara; gagal hapus (mis. file terkunci di Windows) tidak menggagalkan proses."""
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def db_path():
    return current_app.config["DATABASE"]


def bsu_index(con):
    return {r["node_id"]: dict(r) for r in con.execute("SELECT * FROM bsu")}


def runs_list(con):
    return con.execute("SELECT * FROM run ORDER BY id DESC LIMIT 50").fetchall()


def pick_run(con, rid=None, need_done=True):
    if rid:
        r = con.execute("SELECT * FROM run WHERE id=?", (rid,)).fetchone()
        if r:
            return r
    q = "SELECT * FROM run WHERE status='selesai' ORDER BY id DESC LIMIT 1" if need_done else \
        "SELECT * FROM run ORDER BY id DESC LIMIT 1"
    return con.execute(q).fetchone()


def route_view(sched, bsu, day, run_prm=None):
    """Data peta, daftar rute, Gantt, dan utilisasi untuk satu hari."""
    routes, groups, util, grows = [], [], [], []
    ci = 0
    cap = float((run_prm or {}).get("kapasitas", 1000))
    for (tgl, veh), s in sched.items():
        if tgl != day:
            continue
        g = dict(plate=veh, trips=[])
        gt = []
        for ti, tr in enumerate(s["trips"], 1):
            color = charts.ROUTE_COLORS[ci % len(charts.ROUTE_COLORS)]
            ci += 1
            stops = [x for x in s["stops"] if x["trip"] == ti]
            dep = bsu[0]
            coords = [[dep["lat"], dep["lng"]]] + [[bsu[x["node"]]["lat"], bsu[x["node"]]["lng"]] for x in stops] + [[dep["lat"], dep["lng"]]]
            routes.append(dict(key=veh, color=color, label=f"{veh} · Trip {ti}", coords=coords, stops=[
                dict(lat=bsu[x["node"]]["lat"], lng=bsu[x["node"]]["lng"], no=x["urutan"], nama=bsu[x["node"]]["nama"],
                     kode=bsu[x["node"]]["kode"] or "-", kg=num(x["kg"]), tiba=hhmm(x["tiba"]),
                     tw=f'{bsu[x["node"]]["jam_mulai"]}–{bsu[x["node"]]["jam_selesai"]}') for x in stops]))
            g["trips"].append(dict(c=color, t=f"Trip {ti}", ri=len(routes) - 1, jam=f'{hhmm(tr["berangkat"])}–{hhmm(tr["kembali"])}',
                                   info=f'{tr["n"]} kunjungan · {num(tr["km"], 1)} km · {num(tr["kg"])} kg'))
            util.append(dict(lbl=f"{veh} · Trip {ti}", pct=tr["kg"] / cap * 100, c=color))
            gt.append(dict(berangkat=tr["berangkat"], kembali=tr["kembali"], color=color,
                           text=f'Trip {ti} · {hhmm(tr["berangkat"])}–{hhmm(tr["kembali"])}',
                           bongkar=(run_prm or {}).get("bongkar", 30)))
        groups.append(g)
        grows.append(dict(label=veh, trips=gt))
    return routes, groups, util, grows


def day_stats(ev, day):
    d = ev["per_day"].get(day)
    if not d:
        return None
    sch = [s for (t, v), s in ev["sched"].items() if t == day]
    loads = [tr["kg"] for s in sch for tr in s["trips"]]
    stops = [x for s in sch for x in s["stops"]]
    ok = sum(1 for x in stops if x["ok"])
    return dict(km=d["km"], jam=d["jam"], trip=d["trip"], kg=d["kg"], n=d["n"], veh=len(sch),
                util=(sum(loads) / len(loads) / 10) if loads else 0, tw=(ok / len(stops) * 100) if stops else 0, ok=ok)


def gauge(pct):
    """Titik akhir busur gauge setengah lingkaran (pusat 60,62; r 48)."""
    p = max(0.0, min(1.0, (pct or 0) / 100))
    th = math.pi * (1 - p)
    return dict(x=round(60 + 48 * math.cos(th), 2), y=round(62 - 48 * math.sin(th), 2), p=pct)


def depot_json(bsu):
    d = bsu.get(0)
    return dict(lat=d["lat"], lng=d["lng"], nama=d["nama"]) if d else None


def gray_points(bsu):
    return [dict(lat=b["lat"], lng=b["lng"], c="#9AAA9F") for b in bsu.values()
            if not b["is_depot"] and b["aktif"] and b["lat"] is not None]


# ------------------------------------------------------------------ 1. Command Center
@bp.route("/")
def command():
    con = get_db()
    st = settings(con)
    runs = runs_list(con)
    run = pick_run(con, request.args.get("run", type=int))
    running = con.execute("SELECT * FROM run WHERE status IN ('antre','berjalan') ORDER BY id DESC LIMIT 1").fetchone()
    n_veh = con.execute("SELECT COUNT(*) FROM kendaraan WHERE status='Aktif'").fetchone()[0]
    has_master = con.execute("SELECT COUNT(*) FROM bsu").fetchone()[0] > 0
    base_dates = [r[0] for r in con.execute("SELECT DISTINCT tanggal FROM baseline ORDER BY tanggal")]
    last = runner.run_params(run) if run else {}
    form = dict(tipe=last.get("tipe", "periodik"), tanggal=last.get("tanggal") or (base_dates[0] if base_dates else date.today().isoformat()),
                durasi=last.get("durasi", "minggu"), n_armada=last.get("n_armada", n_veh or 3),
                kapasitas=last.get("kapasitas", 1000), maks_trip=last.get("maks_trip", 2),
                layanan=last.get("layanan", st["layanan_menit"]), jam_mulai=last.get("jam_mulai", st["jam_mulai"]),
                jam_selesai=last.get("jam_selesai", st["jam_selesai"]), time_limit=last.get("time_limit", 30),
                first_solution=last.get("first_solution", "PARALLEL_CHEAPEST_INSERTION"))
    view = None
    if run and run["status"] == "selesai":
        prm = runner.run_params(run)
        bsu = bsu_index(con)
        plans = runner.plans_from_run(con, run["id"])
        ev = runner.evaluate(con, db_path(), plans, prm.get("kapasitas", 1000), prm)
        days = sorted(ev["per_day"])
        day = request.args.get("tanggal") if request.args.get("tanggal") in days else (days[0] if days else None)
        routes, groups, util, grows = route_view(ev["sched"], bsu, day, prm)
        eks = None
        if day in base_dates:
            evb = runner.evaluate(con, db_path(), runner.plans_from_baseline(con, [day], prm.get("kapasitas", 1000)),
                                  prm.get("kapasitas", 1000), prm)
            eks = day_stats(evb, day)
        uns = con.execute("SELECT periode, node_id, kg, wajib FROM run_unserved WHERE run_id=? ORDER BY wajib DESC, kg DESC",
                          (run["id"],)).fetchall()
        g = charts.gantt(grows, runner.to_min(prm["jam_mulai"]), runner.to_min(prm["jam_selesai"])) if grows else None
        view = dict(prm=prm, ev=ev, days=days, day=day, stats=day_stats(ev, day) if day else None, eks=eks,
                    groups=groups, util=util, gantt=g, unserved=[dict(u) | {"nama": bsu.get(u["node_id"], {}).get("nama", "?")} for u in uns],
                    mapdata=dict(depot=depot_json(bsu), pts=gray_points(bsu), routes=routes,
                                 roadUrl=url_for("main.road_geometry", run=run["id"], tanggal=day) if day else None),
                    vehicles=[g_["plate"] for g_ in groups])
        if view["stats"]:
            view["gauge"] = gauge(view["stats"]["tw"])
    return render_template("command.html", runs=runs, run=run, running=running, form=form, view=view,
                           has_master=has_master, base_dates=base_dates, tipe=runner.TIPE, durasi=runner.DURASI)


@bp.route("/run", methods=["POST"])
def run_start():
    con = get_db()
    if con.execute("SELECT COUNT(*) FROM bsu").fetchone()[0] == 0:
        flash("Impor data master terlebih dahulu di menu Master Data BSU.", "err")
        return redirect(url_for("main.command"))
    if con.execute("SELECT COUNT(*) FROM run WHERE status IN ('antre','berjalan')").fetchone()[0]:
        flash("Masih ada optimasi yang berjalan. Tunggu sampai selesai.", "warn")
        return redirect(url_for("main.command"))
    rid = runner.start_run(current_app._get_current_object(), request.form)
    return redirect(url_for("main.command", run=rid))


@bp.route("/api/run/<int:rid>")
def run_status(rid):
    r = get_db().execute("SELECT id, status, progress, message FROM run WHERE id=?", (rid,)).fetchone()
    if not r:
        abort(404)
    return jsonify(dict(r))


@bp.route("/run/<int:rid>/hapus", methods=["POST"])
def run_delete(rid):
    con = get_db()
    for t in ("run_stop", "run_unserved"):
        con.execute(f"DELETE FROM {t} WHERE run_id=?", (rid,))
    con.execute("DELETE FROM run WHERE id=? AND status NOT IN ('antre','berjalan')", (rid,))
    audit(con, "hapus", f"run:{rid}")
    con.commit()
    flash(f"Hasil optimasi #{rid} dihapus.", "ok")
    return redirect(url_for("main.command"))


# ------------------------------------------------------------------ 2. Master Data
PER_PAGE = 15


@bp.route("/master")
def master():
    con = get_db()
    st = settings(con)
    bsu_all = [dict(r) for r in con.execute("SELECT * FROM bsu ORDER BY node_id")]
    nodes = [b for b in bsu_all if not b["is_depot"]]
    for b in bsu_all:
        b["grp"] = rules.group(b["kategori"], b["catatan"])
        b["warna"] = rules.GROUP_COLOR.get(b["grp"], "#16A34A")
        b["wil"], b["kec"] = W.lokasi(b["lat"], b["lng"])
    aktif = [b for b in nodes if b["aktif"]]
    q = (request.args.get("q") or "").strip().lower()
    kat = request.args.get("kat") or ""
    wil = request.args.get("wil") or ""
    status = request.args.get("status") or "aktif"
    rows = [b for b in nodes
            if (not q or q in (b["nama"] or "").lower() or q in (b["kode"] or "").lower() or q == str(b["node_id"]))
            and (not kat or b["grp"] == kat)
            and (not wil or b["wil"] == wil)
            and (status == "semua" or (status == "aktif") == bool(b["aktif"]))]
    page = max(1, request.args.get("page", 1, type=int))
    pages = max(1, math.ceil(len(rows) / PER_PAGE))
    page = min(page, pages)
    gc = Counter(b["grp"] for b in aktif)
    wc = Counter(b["wil"] for b in aktif)
    kc = Counter((b["wil"], b["kec"]) for b in aktif if b["kec"])
    wil_list = [w for w in W.WILAYAH + [W.LUAR] if w in W.WILAYAH or wc.get(w)]
    wil_kec = {w: sorted(((k, n) for (w2, k), n in kc.items() if w2 == w), key=lambda x: (-x[1], x[0])) for w in wil_list}
    hc = Counter()
    for b in aktif:
        h = (b["hari"] or "").lower()
        if "fleksibel" in h or not h:
            hc["Fleksibel / Rute Wilayah"] += 1
        elif "," in h or " - " in h:
            hc["Kombinasi beberapa hari"] += 1
        else:
            hc[(b["hari"] or "").strip().title()] += 1
    hari_order = ["Fleksibel / Rute Wilayah"] + rules.HARI[:6] + ["Kombinasi beberapa hari"]
    last_import = json.loads(st.get("last_import") or "null")
    last_base = json.loads(st.get("last_baseline") or "null")
    cap = 1000
    temuan = list((last_import or {}).get("issues", []))
    est = con.execute("SELECT COUNT(*) FROM matrix WHERE estimasi=1").fetchone()[0]
    if est:
        temuan.insert(0, f"{num(est)} pasangan jarak/waktu masih berupa estimasi (BSU baru atau koordinat diubah). Impor matriks terbaru untuk menggantinya.")
    edit_id = request.args.get("edit", type=int)
    edit = next((b for b in bsu_all if b["node_id"] == edit_id), None) if edit_id is not None else None
    preview = session.get("import_preview")
    kendaraan = con.execute("SELECT * FROM kendaraan ORDER BY id").fetchall()
    return render_template(
        "master.html", st=st, rows=rows[(page - 1) * PER_PAGE: page * PER_PAGE], total=len(rows), page=page, pages=pages,
        q=q, kat=kat, wil=wil, status=status, groups=rules.GROUPS, wil_list=wil_list, wc=wc, wmax=max(wc.values() or [1]),
        wil_kec=wil_kec, wil_color=W.WARNA, gc=gc, gmax=max(gc.values() or [1]),
        hari=[(h, hc.get(h, 0)) for h in hari_order], hmax=max(hc.values() or [1]),
        n_bsu=len(nodes), n_aktif=len(aktif), coords=sum(1 for b in nodes if b["lat"] is not None),
        demand=sum(b["demand"] or 0 for b in aktif), tw_khusus=sum(1 for b in aktif if (b["jam_mulai"], b["jam_selesai"]) != ("08:00", "16:00")),
        over=sum(1 for b in aktif if (b["demand"] or 0) > cap), temuan=temuan, last_import=last_import, last_base=last_base,
        edit=edit, preview=preview, kendaraan=kendaraan, kategori_opsi=sorted({b["kategori"] for b in nodes if b["kategori"]}),
        hari_list=rules.HARI[:6], colors=rules.GROUP_COLOR, map_status=roads.status(),
        lalin_avg=traffic.avg_factor(runner.to_min(st["jam_mulai"]), runner.to_min(st["jam_selesai"]),
                                     traffic.parse(st.get("lalin_profil", ""))),
        mapdata=dict(depot=depot_json({b["node_id"]: b for b in bsu_all}), pts=[
            dict(lat=b["lat"], lng=b["lng"], c=b["warna"], nama=b["nama"], id=b["node_id"], kat=b["grp"], kg=num(b["demand"], 1),
                 w=b["wil"], k=b["kec"])
            for b in aktif if b["lat"] is not None],
            wilayahUrl=url_for("static", filename="data/wilayah.geojson"), wilColor=W.WARNA),
        form_hari=set(rules.HARI[d] for d in rules.allowed_weekdays(edit["hari"])) if edit and "fleksibel" not in (edit["hari"] or "").lower() else set(),
        form_flex=(not edit) or "fleksibel" in (edit["hari"] or "").lower())


@bp.route("/master/template.xlsx")
def master_template():
    path = io.BytesIO()
    excel_io.write_master(path, [dict(node_id=0, nama="DEPOT PUSAT (BANK SAMPAH BERSINAR)", kode="DEPOT-00",
                                      alamat="", lat=-6.9818, lng=107.6322, kontak="", demand=0, kategori="Depot Utama",
                                      hari="Senin - Sabtu", jam_mulai="08:00", jam_selesai="17:00", catatan="Depot Pusat BSB")],
                          ids=[0], template=True)
    path.seek(0)
    return send_file(path, as_attachment=True, download_name="TEMPLATE_MASTER_DATA_BANK_SAMPAH_BERSINAR.xlsx")


@bp.route("/master/export.xlsx")
def master_export():
    con = get_db()
    ids, pos, KM, MN, _ = D.load_matrix(con, db_path())
    only = request.args.get("ids")
    rows = [dict(r) for r in con.execute("SELECT * FROM bsu ORDER BY node_id")]
    if only:
        keep = {0} | {int(x) for x in only.split(",") if x.strip().isdigit()}
        rows = [r for r in rows if r["node_id"] in keep]
        sel = [pos[r["node_id"]] for r in rows]
        KM, MN, ids = KM[sel][:, sel], MN[sel][:, sel], [r["node_id"] for r in rows]
    buf = io.BytesIO()
    excel_io.write_master(buf, rows, ids, KM, MN)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f"MASTER_DATA_BSB_{date.today():%Y%m%d}.xlsx")


@bp.route("/master/impor", methods=["POST"])
def master_import():
    f = request.files.get("file")
    jenis = request.form.get("jenis", "master")
    if not f or not f.filename:
        flash("Pilih file Excel terlebih dahulu.", "err")
        return redirect(url_for("main.master"))
    token = uuid.uuid4().hex
    path = os.path.join(current_app.config["UPLOAD_DIR"], f"{token}.xlsx")
    f.save(path)
    con = get_db()
    try:
        if jenis == "jadwal":
            rows = excel_io.parse_jadwal(path)
            info = D.apply_jadwal(con, rows, f.filename)
            msg = f"Data eksisting diimpor: {info['baris']} kunjungan, {info['hari']} hari."
            if info["n_tidak_cocok"]:
                flash(msg + f" {info['n_tidak_cocok']} baris tidak cocok dengan master: {', '.join(info['tidak_cocok'][:5])}", "warn")
            else:
                flash(msg, "ok")
            safe_remove(path)
            return redirect(url_for("main.master"))
        parsed = excel_io.parse_master(path)
        pv = D.preview_master(con, parsed)
    except Exception as e:  # noqa: BLE001
        flash(f"File tidak dapat dibaca: {e}", "err")
        safe_remove(path)
        return redirect(url_for("main.master"))
    session["import_preview"] = dict(pv, token=token, file=f.filename, mode=request.form.get("mode", "upsert"))
    return redirect(url_for("main.master") + "#impor")


@bp.route("/master/impor/simpan", methods=["POST"])
def master_import_confirm():
    pv = session.pop("import_preview", None)
    if not pv or request.form.get("batal"):
        if pv:
            p = os.path.join(current_app.config["UPLOAD_DIR"], f"{pv['token']}.xlsx")
            safe_remove(p)
        flash("Impor dibatalkan.", "warn")
        return redirect(url_for("main.master"))
    path = os.path.join(current_app.config["UPLOAD_DIR"], f"{pv['token']}.xlsx")
    parsed = excel_io.parse_master(path)
    info = D.apply_master(get_db(), parsed, request.form.get("mode", pv["mode"]), pv["file"])
    safe_remove(path)
    flash(f"Impor berhasil: {info['valid']} baris disimpan ({'ganti semua' if info['mode'] == 'replace' else 'tambah & perbarui'}).", "ok")
    return redirect(url_for("main.master"))


@bp.route("/master/bsu", methods=["POST"])
@bp.route("/master/bsu/<int:nid>", methods=["POST"])
def bsu_save(nid=None):
    con = get_db()
    d = D.bsu_from_form(request.form)
    err = D.validate_bsu(con, d, nid)
    warn = [e for e in err if e.startswith("Kode customer")]
    err = [e for e in err if not e.startswith("Kode customer")]
    if err:
        flash("Data belum disimpan: " + " ".join(err), "err")
        return redirect(url_for("main.master", edit=nid) if nid is not None else url_for("main.master"))
    if nid is None:
        nid = D.create_bsu(con, d)
        flash(f"BSU baru N{nid} · {d['nama']} ditambahkan. Jarak/waktu ke titik lain diisi estimasi.", "ok")
    else:
        moved = D.update_bsu(con, nid, d)
        flash(f"Perubahan N{nid} · {d['nama']} disimpan." + (" Koordinat berubah: jarak/waktu diisi estimasi." if moved else ""), "ok")
    if warn:
        flash(warn[0] + " Pastikan ini memang cabang/lokasi lain.", "warn")
    return redirect(url_for("main.master", edit=nid))


@bp.route("/master/bsu/hapus", methods=["POST"])
def bsu_delete():
    con = get_db()
    ids = [int(x) for x in (request.form.get("ids") or "").split(",") if x.strip().isdigit()]
    ids = [i for i in ids if i != 0]
    if not ids:
        flash("Tidak ada BSU yang dipilih.", "warn")
    elif request.form.get("mode") == "permanen":
        D.delete_bsu(con, ids)
        flash(f"{len(ids)} BSU dihapus permanen beserta baris/kolom matriksnya.", "ok")
    else:
        D.deactivate_bsu(con, ids)
        flash(f"{len(ids)} BSU dinonaktifkan. Data dan riwayatnya tetap tersimpan.", "ok")
    return redirect(url_for("main.master"))


@bp.route("/master/bsu/aktifkan", methods=["POST"])
def bsu_activate():
    con = get_db()
    ids = [int(x) for x in (request.form.get("ids") or "").split(",") if x.strip().isdigit()]
    con.executemany("UPDATE bsu SET aktif=1 WHERE node_id=?", [(i,) for i in ids])
    audit(con, "aktifkan", "bsu", ids)
    D.bump_version(con)
    con.commit()
    flash(f"{len(ids)} BSU diaktifkan kembali.", "ok")
    return redirect(url_for("main.master", status="semua"))


@bp.route("/master/kendaraan", methods=["POST"])
def kendaraan_save():
    con = get_db()
    f = request.form
    vals = (f.get("nopol", "").strip(), f.get("jenis", "").strip(), float(f.get("kapasitas") or 1000),
            int(f.get("maks_trip") or 2), f.get("status") or "Aktif")
    if not vals[0]:
        flash("Nopol wajib diisi.", "err")
        return redirect(url_for("main.master") + "#armada")
    if f.get("id"):
        con.execute("UPDATE kendaraan SET nopol=?, jenis=?, kapasitas=?, maks_trip=?, status=? WHERE id=?", (*vals, int(f["id"])))
        audit(con, "ubah", f"kendaraan:{f['id']}", vals)
        flash(f"Kendaraan {vals[0]} diperbarui.", "ok")
    else:
        con.execute("INSERT INTO kendaraan(nopol, jenis, kapasitas, maks_trip, status) VALUES (?,?,?,?,?)", vals)
        audit(con, "tambah", "kendaraan", vals)
        flash(f"Kendaraan {vals[0]} ditambahkan.", "ok")
    con.commit()
    return redirect(url_for("main.master") + "#armada")


@bp.route("/master/kendaraan/<int:kid>/hapus", methods=["POST"])
def kendaraan_delete(kid):
    con = get_db()
    con.execute("DELETE FROM kendaraan WHERE id=?", (kid,))
    audit(con, "hapus", f"kendaraan:{kid}")
    con.commit()
    flash("Kendaraan dihapus.", "ok")
    return redirect(url_for("main.master") + "#armada")


@bp.route("/master/parameter", methods=["POST"])
def settings_save():
    con = get_db()
    for k in ("layanan_menit", "jam_mulai", "jam_selesai", "bongkar_menit", "penalti_opsional", "faktor_jalan", "kecepatan_kmj"):
        if request.form.get(k):
            con.execute("INSERT OR REPLACE INTO setting(key, value) VALUES (?,?)", (k, request.form[k].strip().replace(",", ".")))
    if request.form.get("lalin_form"):
        prof = traffic.parse(request.form.get("lalin_profil", ""))
        if request.form.get("lalin_profil", "").strip() and not prof:
            flash("Format profil jam sibuk tidak dikenali. Contoh: 06:30-09:00=1.35; 16:00-19:00=1.45", "err")
        else:
            con.execute("INSERT OR REPLACE INTO setting(key, value) VALUES ('lalin_profil', ?)", (traffic.to_text(prof),))
        con.execute("INSERT OR REPLACE INTO setting(key, value) VALUES ('lalin_aktif', ?)",
                    ("1" if request.form.get("lalin_aktif") else "0",))
    audit(con, "ubah", "parameter", dict(request.form))
    con.commit()
    flash("Parameter operasional disimpan.", "ok")
    return redirect(url_for("main.master") + "#armada")


# ------------------------------------------------------------------ 3. Matrix Viewer
@bp.route("/matriks")
def matrix():
    con = get_db()
    bsu = bsu_index(con)
    st = D.matrix_stats(con, db_path())
    if not st:
        return render_template("matrix.html", empty=True)
    ids, pos, KM, MN, EST = D.load_matrix(con, db_path())
    asal = request.args.get("asal", 0, type=int)
    tujuan = request.args.get("tujuan", type=int)
    if tujuan not in pos:
        tujuan = ids[1] if len(ids) > 1 else 0
    asal = asal if asal in pos else 0
    raw = request.args.get("nodes") or ""
    chosen = [int(x) for x in raw.replace(" ", "").split(",") if x.isdigit() and int(x) in pos][:12]
    if not chosen:
        chosen = [0] + [i for i in ids if i not in (0,)][:5]
    heat_ids = (chosen + [i for i in ids if i not in chosen])[:12]
    snip = chosen[:8]
    km = KM[pos[asal], pos[tujuan]]
    mn = MN[pos[asal], pos[tujuan]]
    heat = []
    hmax = max(1.0, float(max(KM[pos[a], pos[b]] for a in heat_ids for b in heat_ids)))
    for i, a in enumerate(heat_ids):
        for j, b in enumerate(heat_ids):
            v = KM[pos[a], pos[b]]
            heat.append(dict(x=60 + j * 30, y=30 + i * 30, o=round(min(v / hmax, 1) * 0.9 + 0.05, 2),
                             t=f"N{a} → N{b}: {num(v, 2)} km"))
    dep = [float(KM[pos[0], pos[i]]) for i in ids if i != 0] if 0 in pos else []

    def tbl(M, dec):
        return [dict(nama=("Depot Pusat" if a == 0 else bsu[a]["nama"]), id=a,
                     row=[dict(v=num(M[pos[a], pos[b]], dec), est=bool(EST[pos[a], pos[b]])) for b in snip]) for a in snip]
    return render_template("matrix.html", empty=False, st=st, nodes=[(i, bsu[i]["nama"]) for i in ids], asal=asal, tujuan=tujuan,
                           km=km, mn=mn, est=bool(EST[pos[asal], pos[tujuan]]), heat=heat, heat_ids=heat_ids, hmax=hmax,
                           snip=snip, tkm=tbl(KM, 2), tmn=tbl(MN, 1), hist=charts.histogram(dep),
                           nodes_raw=",".join(map(str, chosen)), bsu=bsu)


# ------------------------------------------------------------------ 4. KPI
def kpi_compare(con, run):
    prm = runner.run_params(run)
    cap = prm.get("kapasitas", 1000)
    plans = runner.plans_from_run(con, run["id"])
    ev = runner.evaluate(con, db_path(), plans, cap, prm)
    run_dates = sorted(ev["per_day"])
    start = date.fromisoformat(prm["tanggal"])
    period = [d.isoformat() for d in runner.period_dates(start, prm["durasi"])]
    base_dates = [r[0] for r in con.execute("SELECT DISTINCT tanggal FROM baseline ORDER BY tanggal")]
    common = [d for d in base_dates if d in period]
    evb = runner.evaluate(con, db_path(), runner.plans_from_baseline(con, common, cap), cap, prm) if common else None
    bsu = bsu_index(con)
    opt_nodes = {n for n, b in bsu.items() if rules.is_optional(b["kategori"])}
    served_ops = [(x["node"], x["kg"]) for s in ev["sched"].values() for x in s["stops"] if x["node"] in opt_nodes]
    uns_w = con.execute("SELECT COUNT(*) FROM run_unserved WHERE run_id=? AND wajib=1", (run["id"],)).fetchone()[0]
    wajib_pct = ((run["n_wajib"] - uns_w) / run["n_wajib"] * 100) if run["n_wajib"] else 100
    eks_ops = [(x["node"], x["kg"]) for s in (evb["sched"].values() if evb else []) for x in s["stops"] if x["node"] in opt_nodes]
    return dict(prm=prm, ev=ev, evb=evb, common=common, run_dates=run_dates, wajib_pct=wajib_pct, uns_w=uns_w,
                ops=(len(served_ops), sum(k for _, k in served_ops)), eks_ops=(len(eks_ops), sum(k for _, k in eks_ops)), bsu=bsu)


def pct(a, b):
    if not a:
        return "—", "neutral"
    d = (b - a) / a * 100
    return (("−" if d < 0 else "+") + num(abs(d), 1) + "%"), ("good" if d < 0 else "bad" if d > 0 else "neutral")


def kpi_cards(c):
    ev, evb = c["ev"], c["evb"]
    E = evb or dict(km=None, jam=None, trip=None, util=None, tw=None, kg=None)
    out = []

    def add(label, e, o, delta, cls, ve=None, vo=None, skala=None):
        # ve/vo: nilai numerik untuk grafik batang mini; skala: nilai penuh (100 untuk persen), default = nilai terbesar.
        top = skala or max(ve or 0, vo or 0) or 1
        bar = None
        if vo is not None:
            bar = dict(e=None if ve is None else round(min(100, ve / top * 100), 1), o=round(min(100, vo / top * 100), 1))
        out.append(dict(label=label, e=e, o=o, d=delta, cls=cls, bar=bar))
    d, k = pct(E["km"], ev["km"]); add("1. Total jarak", f"{num(E['km'], 1)} km", f"{num(ev['km'], 1)} km", d, k, E["km"], ev["km"])
    d, k = pct(E["jam"], ev["jam"]); add("2. Total waktu", f"{num(E['jam'], 1)} jam", f"{num(ev['jam'], 1)} jam", d, k, E["jam"], ev["jam"])
    d, k = pct(E["trip"], ev["trip"]); add("3. Jumlah trip", num(E["trip"]), num(ev["trip"]), d, k, E["trip"], ev["trip"])
    if E["util"] is not None:
        dd = ev["util"] - E["util"]
        add("4. Utilisasi kapasitas", f"{num(E['util'], 1)}%", f"{num(ev['util'], 1)}%", ("+" if dd >= 0 else "−") + num(abs(dd), 1) + " poin", "good" if dd > 0 else "bad" if dd < 0 else "neutral", E["util"], ev["util"], 100)
    else:
        add("4. Utilisasi kapasitas", "—", f"{num(ev['util'], 1)}%", "—", "neutral", None, ev["util"], 100)
    add("5. Layanan wajib", "100%" if evb else "—", f"{num(c['wajib_pct'], 1)}%",
        "Tetap" if c["wajib_pct"] >= 99.95 else f"{c['uns_w']} tidak terlayani", "neutral" if c["wajib_pct"] >= 99.95 else "bad", 100 if evb else None, c["wajib_pct"], 100)
    eo, oo = c["eks_ops"], c["ops"]
    add("6. Layanan opsional", f"{eo[0]} titik · {num(eo[1])} kg" if evb else "—", f"{oo[0]} titik · {num(oo[1])} kg",
        (("+" if oo[0] >= eo[0] else "−") + str(abs(oo[0] - eo[0])) + " titik") if evb else "—", "good" if evb and oo[0] > eo[0] else "neutral", eo[0] if evb else None, oo[0])
    if E["tw"] is not None:
        dd = ev["tw"] - E["tw"]
        add("7. Kepatuhan time window", f"{num(E['tw'], 1)}%", f"{num(ev['tw'], 1)}%", ("+" if dd >= 0 else "−") + num(abs(dd), 1) + " poin", "good" if dd > 0 else "neutral" if dd == 0 else "bad", E["tw"], ev["tw"], 100)
    else:
        add("7. Kepatuhan time window", "—", f"{num(ev['tw'], 1)}%", "—", "neutral", None, ev["tw"], 100)
    if E["kg"] is not None:
        dk = ev["kg"] - E["kg"]
        add("8. Sampah terangkut", f"{num(E['kg'])} kg", f"{num(ev['kg'])} kg", "Tetap" if abs(dk) < 1 else (("+" if dk > 0 else "−") + num(abs(dk) / E["kg"] * 100, 1) + "%"), "neutral" if abs(dk) < 1 else "good" if dk > 0 else "bad", E["kg"], ev["kg"])
    else:
        add("8. Sampah terangkut", "—", f"{num(ev['kg'])} kg", "—", "neutral", None, ev["kg"])
    return out


@bp.route("/kpi")
def kpi():
    con = get_db()
    runs = [r for r in runs_list(con) if r["status"] == "selesai"]
    run = pick_run(con, request.args.get("run", type=int))
    if not run or run["status"] != "selesai":
        return render_template("kpi.html", runs=runs, run=None)
    c = kpi_compare(con, run)
    ev, evb = c["ev"], c["evb"]
    days = sorted(set(ev["per_day"]) | set(evb["per_day"] if evb else []))
    a_km = [evb["per_day"].get(d, {}).get("km", 0) if evb else 0 for d in days]
    b_km = [ev["per_day"].get(d, {}).get("km", 0) for d in days]
    a_tr = [evb["per_day"].get(d, {}).get("trip", 0) if evb else 0 for d in days]
    b_tr = [ev["per_day"].get(d, {}).get("trip", 0) for d in days]
    a_jam = [evb["per_day"].get(d, {}).get("jam", 0) if evb else 0 for d in days]
    b_jam = [ev["per_day"].get(d, {}).get("jam", 0) for d in days]

    def ringkas(a, b, sat, dec):
        sa, sb = sum(a), sum(b)
        txt = f"Total periode: eksisting {num(sa, dec)} {sat} · optimasi {num(sb, dec)} {sat}"
        if sa:
            txt += f" ({'−' if sb <= sa else '+'}{num(abs(sb - sa) / sa * 100, 1)}%)"
        return txt
    labels = [str(int(d[-2:])) for d in days]
    common_days = [d for d in days if d in ev["per_day"] and evb and d in evb["per_day"]]
    day = request.args.get("tanggal") if request.args.get("tanggal") in common_days else (common_days[0] if common_days else None)
    mini = None
    if day:
        bsu = c["bsu"]
        r_opt = route_view(ev["sched"], bsu, day, c["prm"])[0]
        r_eks = route_view(evb["sched"], bsu, day, c["prm"])[0]
        mini = dict(day=day,
                    eks=dict(depot=depot_json(bsu), routes=r_eks, roadUrl=url_for("main.road_geometry", run=run["id"], tanggal=day, sumber="eks")),
                    opt=dict(depot=depot_json(bsu), routes=r_opt, roadUrl=url_for("main.road_geometry", run=run["id"], tanggal=day)),
                    s_eks=day_stats(evb, day), s_opt=day_stats(ev, day))
    return render_template("kpi.html", runs=runs, run=run, c=c, cards=kpi_cards(c),
                           ckm=charts.grouped_bars(labels, a_km, b_km), cjam=charts.grouped_bars(labels, a_jam, b_jam),
                           t_km=ringkas(a_km, b_km, "km", 1), t_jam=ringkas(a_jam, b_jam, "jam", 1), ctr=charts.grouped_bars(labels, a_tr, b_tr, width=640),
                           common_days=common_days, mini=mini, month=days[0][:7] if days else "")


# ------------------------------------------------------------------ 5. Rekap
@bp.route("/rekap")
def rekap():
    con = get_db()
    runs = [r for r in runs_list(con) if r["status"] == "selesai"]
    run = pick_run(con, request.args.get("run", type=int))
    if not run or run["status"] != "selesai":
        return render_template("rekap.html", runs=runs, run=None)
    prm = runner.run_params(run)
    bsu = bsu_index(con)
    ev = runner.evaluate(con, db_path(), runner.plans_from_run(con, run["id"]), prm.get("kapasitas", 1000), prm)
    days = sorted(ev["per_day"])
    day = request.args.get("tanggal") if request.args.get("tanggal") in days else (days[0] if days else None)
    veh_f = request.args.get("kendaraan") or ""
    per_veh, rows = [], []
    ci = 0
    for (tgl, veh), s in ev["sched"].items():
        if tgl != day:
            continue
        colors = []
        for ti, tr in enumerate(s["trips"], 1):
            colors.append(charts.ROUTE_COLORS[ci % len(charts.ROUTE_COLORS)])
            ci += 1
        per_veh.append(dict(veh=veh, km=s["km"], trip=len(s["trips"]), n=len(s["stops"]),
                            kg=sum(t["kg"] for t in s["trips"]), end=max(t["kembali"] for t in s["trips"])))
        if veh_f and veh != veh_f:
            continue
        for x in s["stops"]:
            b = bsu[x["node"]]
            rows.append(dict(veh=veh, c=colors[x["trip"] - 1], trip=x["trip"], no=x["urutan"], nama=b["nama"],
                             kode=b["kode"] or "-", tiba=hhmm(x["tiba"]), kg=x["kg"], tw=f'{b["jam_mulai"]}–{b["jam_selesai"]}'))
    first = date.fromisoformat(days[0]) if days else date.today()
    cal = []
    start = first.replace(day=1)
    pad = start.weekday()
    for _ in range(pad):
        cal.append(None)
    import calendar as _c
    for dd in range(1, _c.monthrange(start.year, start.month)[1] + 1):
        iso = start.replace(day=dd).isoformat()
        cal.append(dict(d=dd, iso=iso, v=ev["per_day"].get(iso)))
    while len(cal) % 7:
        cal.append(None)
    weeks = {}
    for d in days:
        dd = date.fromisoformat(d)
        weeks.setdefault(runner.week_of_month(dd), []).append(dd)
    minggu = [dict(no=k, label=f"Minggu ke-{k} ({v[0]:%d}–{v[-1]:%d} {BULAN[v[-1].month - 1][:3]}) · {len(v)} hari")
              for k, v in sorted(weeks.items())]
    return render_template("rekap.html", runs=runs, run=run, prm=prm, day=day, days=days, per_veh=per_veh, rows=rows, minggu=minggu,
                           minggu_ini=runner.week_of_month(date.fromisoformat(day)) if day else None,
                           cal=cal, veh_f=veh_f, vehs=sorted({v for (t, v) in ev["sched"] if t == day}),
                           bulan=f"{BULAN[start.month - 1]} {start.year}")


@bp.route("/rekap/<int:rid>/<jenis>")
def rekap_download(rid, jenis):
    con = get_db()
    run = con.execute("SELECT * FROM run WHERE id=? AND status='selesai'", (rid,)).fetchone()
    if not run:
        abort(404)
    prm = runner.run_params(run)
    bsu = bsu_index(con)
    ev = runner.evaluate(con, db_path(), runner.plans_from_run(con, rid), prm.get("kapasitas", 1000), prm)
    if jenis == "harian":
        day = request.args.get("tanggal")
        buf = reports.jadwal_xlsx(ev, bsu, [day] if day else None, f"Jadwal {day}")
        return send_file(buf, as_attachment=True, download_name=f"JADWAL_DRIVER_{day}.xlsx")
    if jenis == "bulanan":
        uns = con.execute("SELECT * FROM run_unserved WHERE run_id=?", (rid,)).fetchall()
        buf = reports.jadwal_xlsx(ev, bsu, None, "Rekap", unserved=uns, ringkasan=True)
        return send_file(buf, as_attachment=True, download_name=f"REKAP_RUN_{rid}.xlsx")
    if jenis == "periode":
        days = sorted(ev["per_day"])
        mg = request.args.get("minggu", type=int)
        if mg:
            days = [d for d in days if runner.week_of_month(date.fromisoformat(d)) == mg]
            if not days:
                abort(404)
            d0, d1 = date.fromisoformat(days[0]), date.fromisoformat(days[-1])
            judul = f"Minggu ke-{mg} ({d0:%d}–{d1:%d} {BULAN[d1.month - 1]} {d1.year})"
            fname = f"JADWAL_RUTE_MINGGU_{mg}_RUN_{rid}.xlsx"
        else:
            d0 = date.fromisoformat(days[0]) if days else date.today()
            judul = f"Bulan {BULAN[d0.month - 1]} {d0.year}"
            fname = f"JADWAL_RUTE_BULAN_{d0:%Y_%m}_RUN_{rid}.xlsx"
        dset = set(days)
        uns = [u for u in con.execute("SELECT * FROM run_unserved WHERE run_id=?", (rid,)).fetchall()
               if not mg or f"minggu ke-{mg}" in (u["periode"] or "") or any(d in (u["periode"] or "") for d in dset)]
        buf = reports.jadwal_periode_xlsx(ev, bsu, days, judul, runner.week_of_month, uns)
        return send_file(buf, as_attachment=True, download_name=fname)
    if jenis == "rute":
        buf = reports.rute_kendaraan_xlsx(ev, bsu)
        return send_file(buf, as_attachment=True, download_name=f"RUTE_PER_KENDARAAN_RUN_{rid}.xlsx")
    if jenis == "kpi":
        c = kpi_compare(con, run)
        buf = reports.kpi_pdf(run, c, kpi_cards(c))
        return send_file(buf, as_attachment=True, download_name=f"LAPORAN_KPI_RUN_{rid}.pdf")
    abort(404)


# ------------------------------------------------------------------ rute jalan & lalu lintas
@bp.route("/api/jalan")
def road_geometry():
    """Geometri rute mengikuti jalan (OSRM) + ETA lalu lintas (TomTom bila ada) untuk satu hari."""
    con = get_db()
    run = con.execute("SELECT * FROM run WHERE id=? AND status='selesai'", (request.args.get("run", type=int),)).fetchone()
    day = request.args.get("tanggal")
    if not run or not day:
        abort(404)
    prm = runner.run_params(run)
    cap = prm.get("kapasitas", 1000)
    if request.args.get("sumber") == "eks":
        plans = runner.plans_from_baseline(con, [day], cap)
    else:
        plans = {k: v for k, v in runner.plans_from_run(con, run["id"]).items() if k[0] == day}
    ev = runner.evaluate(con, db_path(), plans, cap, prm)
    bsu = bsu_index(con)
    st = roads.status()
    dep = (bsu[0]["lat"], bsu[0]["lng"])
    d = date.fromisoformat(day)
    out, tot_road, tot_matrix, tot_delay = [], 0.0, 0.0, 0.0
    for (tgl, veh), s in ev["sched"].items():
        if tgl != day:
            continue
        for ti, tr in enumerate(s["trips"], 1):
            stops = [x for x in s["stops"] if x["trip"] == ti]
            pts = [dep] + [(bsu[x["node"]]["lat"], bsu[x["node"]]["lng"]) for x in stops] + [dep]
            item = {"key": veh, "trip": ti, "matrix_km": round(tr["km"], 2)}
            tot_matrix += tr["km"]
            r = roads.osrm_route(con, pts) if st["osrm"] else None
            if r:
                item.update(coords=r["coords"], road_km=r["km"], road_min=r["min"])
                tot_road += r["km"]
            if st["tomtom"]:
                tt = roads.tomtom_route(con, pts, d, int(tr["berangkat"]))
                if tt:
                    t = tr["berangkat"]
                    etas = []
                    for k, leg in enumerate(tt["legs"][:len(stops)]):
                        t += leg["min"]
                        a = runner.to_min(bsu[stops[k]["node"]]["jam_mulai"])
                        t = max(t, a)
                        etas.append(hhmm(t))
                        t += bsu[stops[k]["node"]].get("layanan_menit") or prm.get("layanan", 15)
                    item.update(eta=etas, delay=tt["delay"], traffic_min=tt["min"])
                    if not item.get("coords") and tt["coords"]:
                        item["coords"] = tt["coords"]
                        item["road_km"] = tt["km"]
                    tot_delay += tt["delay"]
            out.append(item)
    if st["osrm"]:
        sumber = "Rute jalan: OSRM (OpenStreetMap)" + (" · server demo publik" if st["osrm_url"] == roads.PUBLIC_OSRM else "")
    elif st["tomtom"]:
        sumber = "Rute jalan: TomTom"
    else:
        sumber = f"Rute jalan belum tersedia (OSRM {st['osrm_msg']}); peta menampilkan garis lurus"
    return jsonify(routes=out, sumber=sumber, osrm=st["osrm"], tomtom=st["tomtom"],
                   road_km=round(tot_road, 1), matrix_km=round(tot_matrix, 1), delay=round(tot_delay, 1),
                   lalin=bool(prm.get("lalin")))


@bp.route("/tiles/lalin/<int:z>/<int:x>/<int:y>.png")
def traffic_tile(z, x, y):
    data = roads.traffic_tile(z, x, y)
    if data is None:
        abort(404)
    return Response(data, mimetype="image/png", headers={"Cache-Control": "public, max-age=120"})


@bp.route("/api/layanan-peta")
def map_services():
    return jsonify(roads.status())


@bp.route("/api/matriks/semua")
def matrix_all():
    """Seluruh matriks sekaligus (untuk tampilan gulir virtual). Dikompres gzip agar ringan dikirim."""
    import gzip
    con = get_db()
    ids, pos, KM, MN, EST = D.load_matrix(con, db_path())
    n = len(ids)
    names = {r["node_id"]: r["nama"] for r in con.execute("SELECT node_id, nama FROM bsu")}
    menit = request.args.get("jenis") == "menit"
    M = MN if menit else KM
    dec = 1 if menit else 2
    if n:
        idx = [pos[a] for a in ids]
        sub = np.asarray(M, dtype=float)[np.ix_(idx, idx)]
        est = np.asarray(EST, dtype=bool)[np.ix_(idx, idx)]
        vals = [None if v != v else v for v in np.round(sub, dec).ravel().tolist()]
        est_idx = np.flatnonzero(est).tolist()
        vmax = float(np.nanmax(sub)) if np.isfinite(sub).any() else 1.0
    else:
        vals, est_idx, vmax = [], [], 1.0
    body = json.dumps({"n": n, "ids": ids, "names": [names.get(a, "") for a in ids], "vals": vals,
                       "est": est_idx, "vmax": vmax, "satuan": "menit" if menit else "km", "dec": dec},
                      separators=(",", ":")).encode()
    resp = Response(body, mimetype="application/json")
    if "gzip" in request.headers.get("Accept-Encoding", ""):
        resp.set_data(gzip.compress(body, 6))
        resp.headers["Content-Encoding"] = "gzip"
    resp.headers["Vary"] = "Accept-Encoding"
    resp.headers["Cache-Control"] = "private, max-age=60"
    return resp


@bp.route("/api/matriks")
def matrix_block():
    """Satu blok matriks lengkap (baris r0.., kolom c0..) untuk tampilan Matriks lengkap."""
    con = get_db()
    ids, pos, KM, MN, EST = D.load_matrix(con, db_path())
    n = len(ids)
    if not n:
        return jsonify(n=0)
    M = MN if request.args.get("jenis") == "menit" else KM
    nr = max(1, min(200, request.args.get("nr", 50, type=int)))
    nc = max(1, min(200, request.args.get("nc", 25, type=int)))
    r0 = max(0, min(n - 1, request.args.get("r0", 0, type=int)))
    c0 = max(0, min(n - 1, request.args.get("c0", 0, type=int)))
    rows, cols = ids[r0:r0 + nr], ids[c0:c0 + nc]
    names = {r["node_id"]: r["nama"] for r in con.execute("SELECT node_id, nama FROM bsu")}
    dec = 1 if M is MN else 2
    vals = [[None if M[pos[a], pos[b]] != M[pos[a], pos[b]] else round(float(M[pos[a], pos[b]]), dec) for b in cols] for a in rows]
    est = [[bool(EST[pos[a], pos[b]]) for b in cols] for a in rows]
    vmax = float(np.nanmax(M)) if n else 1.0
    return jsonify(n=n, r0=r0, c0=c0, rows=[[a, names.get(a, "")] for a in rows], cols=[[b, names.get(b, "")] for b in cols],
                   vals=vals, est=est, vmax=vmax, ids=ids, satuan="menit" if M is MN else "km")
