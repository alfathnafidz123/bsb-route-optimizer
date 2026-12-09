"""Operasi data master: impor, CRUD, matriks, baseline."""
import json
import math
import re
from datetime import datetime

import numpy as np

from ..db import audit, settings
from . import rules

BSU_FIELDS = ["node_id", "nama", "kode", "alamat", "lat", "lng", "kontak", "demand",
              "kategori", "hari", "jam_mulai", "jam_selesai", "catatan", "is_depot", "layanan_menit"]

_matrix_cache = {}


def now():
    return datetime.now().isoformat(timespec="seconds")


def bump_version(con):
    v = int(settings(con).get("data_version", "0")) + 1
    con.execute("INSERT OR REPLACE INTO setting(key, value) VALUES ('data_version', ?)", (str(v),))


def norm_kode(k):
    return re.sub(r"[^A-Z0-9]", "", str(k or "").upper())


# ------------------------------------------------------------------ impor master
def preview_master(con, parsed):
    existing = {r["node_id"]: dict(r) for r in con.execute("SELECT * FROM bsu")}
    baru, diperbarui = 0, 0
    for r in parsed["rows"]:
        old = existing.get(r["node_id"])
        if old is None:
            baru += 1
        elif any(str(old.get(k)) != str(r.get(k)) for k in BSU_FIELDS if k != "is_depot"):
            diperbarui += 1
    return {"valid": len(parsed["rows"]), "baru": baru, "diperbarui": diperbarui,
            "error": len(parsed["errors"]), "errors": parsed["errors"][:50], "issues": parsed["issues"]}


def apply_master(con, parsed, mode, filename):
    if mode == "replace":
        con.execute("DELETE FROM bsu")
        con.execute("DELETE FROM matrix")
    ts = now()
    con.executemany(
        """INSERT INTO bsu(node_id, nama, kode, alamat, lat, lng, kontak, demand, kategori, hari,
                           jam_mulai, jam_selesai, catatan, is_depot, aktif, updated_at,
                           layanan_menit, muatan_acuan, sumber_muatan)
           VALUES (:node_id, :nama, :kode, :alamat, :lat, :lng, :kontak, :demand, :kategori, :hari,
                   :jam_mulai, :jam_selesai, :catatan, :is_depot, 1, :ts,
                   :layanan_menit, :muatan_acuan, :sumber_muatan)
           ON CONFLICT(node_id) DO UPDATE SET nama=excluded.nama, kode=excluded.kode, alamat=excluded.alamat,
             layanan_menit=excluded.layanan_menit, muatan_acuan=excluded.muatan_acuan, sumber_muatan=excluded.sumber_muatan,
             lat=excluded.lat, lng=excluded.lng, kontak=excluded.kontak, demand=excluded.demand,
             kategori=excluded.kategori, hari=excluded.hari, jam_mulai=excluded.jam_mulai,
             jam_selesai=excluded.jam_selesai, catatan=excluded.catatan, is_depot=excluded.is_depot,
             updated_at=excluded.updated_at""",
        [dict(r, ts=ts) for r in parsed["rows"]],
    )
    ids, KM, MN = parsed["ids"], parsed["km"], parsed["menit"]
    valid = {r["node_id"] for r in parsed["rows"]}
    batch = []
    for i, a in enumerate(ids):
        if a not in valid:
            continue
        for j, b in enumerate(ids):
            if b not in valid:
                continue
            k, m = KM[i, j], MN[i, j]
            if np.isnan(k) or np.isnan(m):
                continue
            batch.append((a, b, float(k), float(m)))
    con.executemany(
        "INSERT OR REPLACE INTO matrix(from_id, to_id, km, menit, estimasi) VALUES (?,?,?,?,0)", batch)
    n_est = fill_estimates(con)
    info = {"file": filename, "waktu": ts, "mode": mode, "valid": len(parsed["rows"]),
            "error": len(parsed["errors"]), "issues": parsed["issues"], "estimasi": n_est}
    con.execute("INSERT OR REPLACE INTO setting(key, value) VALUES ('last_import', ?)",
                (json.dumps(info, ensure_ascii=False),))
    audit(con, "impor", "master", {k: info[k] for k in ("file", "mode", "valid", "error")})
    bump_version(con)
    con.commit()
    return info


# ------------------------------------------------------------------ matriks
def haversine(lat1, lng1, lat2, lng2):
    r = 6371.0
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(lng2 - lng1)
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * r * np.arcsin(np.sqrt(a))


def fill_estimates(con):
    """Isi pasangan yang belum ada di matriks dengan estimasi garis lurus × faktor jalan."""
    st = settings(con)
    f = float(st.get("faktor_jalan", 1.3))
    v = float(st.get("kecepatan_kmj", 20))
    nodes = con.execute("SELECT node_id, lat, lng FROM bsu ORDER BY node_id").fetchall()
    if not nodes:
        return 0
    ids = [n["node_id"] for n in nodes]
    cnt = {r[0]: r[1] for r in con.execute("SELECT from_id, COUNT(*) FROM matrix GROUP BY from_id")}
    need = [i for i in ids if cnt.get(i, 0) < len(ids)]
    if not need:
        return 0
    have = set()
    for r in con.execute("SELECT from_id, to_id FROM matrix"):
        have.add((r[0], r[1]))
    pos = {n["node_id"]: n for n in nodes}
    batch = []
    for a in need:
        na = pos[a]
        for b in ids:
            for pair in ((a, b), (b, a)):
                if pair in have:
                    continue
                have.add(pair)
                p, q = pos[pair[0]], pos[pair[1]]
                km = 0.0 if pair[0] == pair[1] else float(haversine(p["lat"], p["lng"], q["lat"], q["lng"]) * f)
                batch.append((pair[0], pair[1], round(km, 2), round(km / v * 60, 1)))
        del na
    con.executemany("INSERT OR REPLACE INTO matrix(from_id, to_id, km, menit, estimasi) VALUES (?,?,?,?,1)", batch)
    return len(batch)


def reset_node_matrix(con, node_id):
    con.execute("DELETE FROM matrix WHERE (from_id=? OR to_id=?) AND estimasi=1", (node_id, node_id))
    con.execute("DELETE FROM matrix WHERE from_id=? OR to_id=?", (node_id, node_id))
    fill_estimates(con)


def load_matrix(con, db_path):
    """Matriks lengkap sebagai numpy (dengan cache per versi data)."""
    ver = settings(con).get("data_version", "0")
    key = (db_path, ver)
    if key in _matrix_cache:
        return _matrix_cache[key]
    ids = [r[0] for r in con.execute("SELECT node_id FROM bsu ORDER BY node_id")]
    pos = {n: i for i, n in enumerate(ids)}
    n = len(ids)
    KM = np.full((n, n), np.nan)
    MN = np.full((n, n), np.nan)
    EST = np.zeros((n, n), dtype=bool)
    for a, b, k, m, e in con.execute("SELECT from_id, to_id, km, menit, estimasi FROM matrix"):
        if a in pos and b in pos:
            KM[pos[a], pos[b]] = k
            MN[pos[a], pos[b]] = m
            EST[pos[a], pos[b]] = bool(e)
    _matrix_cache.clear()
    _matrix_cache[key] = (ids, pos, KM, MN, EST)
    return _matrix_cache[key]


def matrix_stats(con, db_path):
    ids, pos, KM, MN, EST = load_matrix(con, db_path)
    n = len(ids)
    if n == 0:
        return None
    nan = int(np.isnan(KM).sum() + np.isnan(MN).sum())
    sym = bool(np.nanmax(np.abs(KM - KM.T)) < 1e-6 and np.nanmax(np.abs(MN - MN.T)) < 1e-6)
    off = KM[~np.eye(n, dtype=bool)]
    off = off[off > 0]
    dep = KM[0, 1:] if 0 in pos else np.array([0])
    ratio = (KM / np.where(MN > 0, MN, np.nan)) * 60
    return {"n": n, "nan": nan, "sym": sym, "min": float(np.nanmin(off)) if off.size else 0,
            "max": float(np.nanmax(off)) if off.size else 0, "dep_mean": float(np.nanmean(dep)),
            "speed": float(np.nanmedian(ratio)), "estimasi": int(EST.sum())}


# ------------------------------------------------------------------ CRUD BSU
def bsu_from_form(form):
    def num(k, cast=float):
        v = (form.get(k) or "").strip().replace(",", ".")
        return cast(v) if v else None
    hari = form.getlist("hari") if hasattr(form, "getlist") else form.get("hari", [])
    hari_s = "Fleksibel / Rute Wilayah" if (not hari or "Fleksibel" in hari) else ", ".join(
        [h for h in rules.HARI if h in hari])
    return {
        "nama": (form.get("nama") or "").strip(), "kode": (form.get("kode") or "").strip() or "-",
        "alamat": (form.get("alamat") or "").strip(), "lat": num("lat"), "lng": num("lng"),
        "kontak": (form.get("kontak") or "").strip(), "demand": num("demand"),
        "kategori": (form.get("kategori") or "").strip(), "hari": hari_s,
        "jam_mulai": (form.get("jam_mulai") or "08:00").strip(), "jam_selesai": (form.get("jam_selesai") or "16:00").strip(),
        "catatan": (form.get("catatan") or "").strip() or "-", "aktif": 1 if form.get("aktif") else 0,
        "layanan_menit": num("layanan_menit"),
    }


def validate_bsu(con, d, node_id=None):
    from .excel_io import LAT_RANGE, LNG_RANGE, norm_time, to_min
    err = []
    if not d["nama"]:
        err.append("Nama wajib diisi.")
    if d["lat"] is None or d["lng"] is None:
        err.append("Latitude dan longitude wajib diisi.")
    elif not (LAT_RANGE[0] <= d["lat"] <= LAT_RANGE[1] and LNG_RANGE[0] <= d["lng"] <= LNG_RANGE[1]):
        err.append("Koordinat berada di luar wilayah Bandung Raya.")
    if not d["demand"] or d["demand"] <= 0:
        err.append("Estimasi demand harus lebih dari 0 kg.")
    jm, js = norm_time(d["jam_mulai"], None), norm_time(d["jam_selesai"], None)
    if not jm or not js:
        err.append("Format jam harus HH:MM.")
    elif to_min(jm) >= to_min(js):
        err.append("Jam mulai harus lebih awal dari jam selesai.")
    else:
        d["jam_mulai"], d["jam_selesai"] = jm, js
    if d["kode"] and d["kode"] != "-":
        q = con.execute("SELECT node_id FROM bsu WHERE kode=? AND node_id<>?", (d["kode"], node_id or -1)).fetchone()
        if q:
            err.append(f"Kode customer sudah dipakai N{q[0]}.")
    return err


def create_bsu(con, d):
    nid = (con.execute("SELECT COALESCE(MAX(node_id), 0) + 1 FROM bsu").fetchone()[0])
    con.execute(
        """INSERT INTO bsu(node_id, nama, kode, alamat, lat, lng, kontak, demand, kategori, hari,
           jam_mulai, jam_selesai, catatan, aktif, is_depot, updated_at, layanan_menit)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?)""",
        (nid, d["nama"], d["kode"], d["alamat"], d["lat"], d["lng"], d["kontak"], d["demand"], d["kategori"],
         d["hari"], d["jam_mulai"], d["jam_selesai"], d["catatan"], d["aktif"], now(), d["layanan_menit"]))
    fill_estimates(con)
    audit(con, "tambah", f"bsu:{nid}", d)
    bump_version(con)
    con.commit()
    return nid


def update_bsu(con, nid, d):
    old = dict(con.execute("SELECT * FROM bsu WHERE node_id=?", (nid,)).fetchone())
    con.execute(
        """UPDATE bsu SET nama=?, kode=?, alamat=?, lat=?, lng=?, kontak=?, demand=?, kategori=?, hari=?,
           jam_mulai=?, jam_selesai=?, catatan=?, aktif=?, updated_at=?, layanan_menit=? WHERE node_id=?""",
        (d["nama"], d["kode"], d["alamat"], d["lat"], d["lng"], d["kontak"], d["demand"], d["kategori"], d["hari"],
         d["jam_mulai"], d["jam_selesai"], d["catatan"], d["aktif"], now(), d["layanan_menit"], nid))
    moved = old["lat"] is None or abs((old["lat"] or 0) - d["lat"]) > 1e-6 or abs((old["lng"] or 0) - d["lng"]) > 1e-6
    if moved:
        reset_node_matrix(con, nid)
    audit(con, "ubah", f"bsu:{nid}", {"sebelum": old, "sesudah": d})
    bump_version(con)
    con.commit()
    return moved


def deactivate_bsu(con, ids):
    con.executemany("UPDATE bsu SET aktif=0, updated_at=? WHERE node_id=? AND is_depot=0", [(now(), i) for i in ids])
    audit(con, "nonaktifkan", "bsu", ids)
    bump_version(con)
    con.commit()


def delete_bsu(con, ids):
    ids = [i for i in ids if i != 0]
    for i in ids:
        con.execute("DELETE FROM matrix WHERE from_id=? OR to_id=?", (i, i))
        con.execute("DELETE FROM bsu WHERE node_id=?", (i,))
    audit(con, "hapus", "bsu", ids)
    bump_version(con)
    con.commit()


# ------------------------------------------------------------------ baseline
def apply_jadwal(con, rows, filename):
    bsu = con.execute("SELECT node_id, nama, kode FROM bsu").fetchall()
    by_kode = {norm_kode(b["kode"]): b["node_id"] for b in bsu if b["kode"] and b["kode"] != "-"}
    by_nama = {b["nama"].strip().upper(): b["node_id"] for b in bsu}
    dates = sorted({r["tanggal"] for r in rows})
    con.executemany("DELETE FROM baseline WHERE tanggal=?", [(d,) for d in dates])
    unmatched, seq = [], {}
    batch = []
    for r in rows:
        nid = by_kode.get(norm_kode(r["kode"])) if r["kode"] else None
        if nid is None:
            nid = by_nama.get(r["nama"].upper())
        if nid is None:
            unmatched.append(r["nama"])
        key = (r["tanggal"], r["armada"])
        seq[key] = seq.get(key, 0) + 1
        batch.append((r["tanggal"], r["armada"], r["driver"], nid, r["nama"], seq[key], r["kg"]))
    con.executemany("INSERT INTO baseline(tanggal, armada, driver, node_id, nama, urutan, kg) VALUES (?,?,?,?,?,?,?)", batch)
    info = {"file": filename, "waktu": now(), "baris": len(rows), "hari": len(dates),
            "tidak_cocok": sorted(set(unmatched))[:30], "n_tidak_cocok": len(unmatched)}
    con.execute("INSERT OR REPLACE INTO setting(key, value) VALUES ('last_baseline', ?)", (json.dumps(info, ensure_ascii=False),))
    audit(con, "impor", "baseline", {k: info[k] for k in ("file", "baris", "hari", "n_tidak_cocok")})
    con.commit()
    return info


def fmt_num(x, dec=0):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    s = f"{x:,.{dec}f}"
    return s.replace(",", "#").replace(".", ",").replace("#", ".")
