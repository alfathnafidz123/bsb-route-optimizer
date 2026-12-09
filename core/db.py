"""Akses database SQLite (satu file di folder instance/)."""
import json
import os
import sqlite3
from datetime import datetime

import numpy as np

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.environ.get("BSB_DB", os.path.join(BASE_DIR, "instance", "bsb.sqlite"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS bsu (
    node_id INTEGER PRIMARY KEY,
    nama TEXT NOT NULL,
    kode TEXT,
    alamat TEXT,
    lat REAL,
    lng REAL,
    kontak TEXT,
    demand REAL DEFAULT 0,
    kategori TEXT,
    hari TEXT,
    jam_mulai TEXT DEFAULT '08:00',
    jam_selesai TEXT DEFAULT '16:00',
    catatan TEXT,
    aktif INTEGER DEFAULT 1,
    is_depot INTEGER DEFAULT 0,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS kendaraan (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nopol TEXT UNIQUE NOT NULL,
    jenis TEXT,
    kapasitas REAL DEFAULT 1000,
    maks_trip INTEGER DEFAULT 2,
    status TEXT DEFAULT 'Aktif'
);
CREATE TABLE IF NOT EXISTS params (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS matrix (
    i INTEGER, j INTEGER, km REAL, menit REAL, estimasi INTEGER DEFAULT 0,
    PRIMARY KEY (i, j)
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT, nama TEXT, mode TEXT, tgl_mulai TEXT, tgl_selesai TEXT,
    params_json TEXT, status TEXT, message TEXT, started_at REAL, time_limit REAL,
    durasi_s REAL, objective REAL, feasible INTEGER, violations TEXT
);
CREATE TABLE IF NOT EXISTS run_trips (
    run_id INTEGER, tanggal TEXT, kendaraan TEXT, trip INTEGER,
    berangkat INTEGER, kembali INTEGER, km REAL, kg REAL, n INTEGER, kapasitas REAL
);
CREATE TABLE IF NOT EXISTS run_stops (
    run_id INTEGER, tanggal TEXT, kendaraan TEXT, trip INTEGER, urutan INTEGER,
    node_id INTEGER, nama TEXT, kode TEXT, tiba INTEGER, mulai INTEGER, selesai INTEGER,
    kg REAL, muatan_kum REAL, tw_mulai INTEGER, tw_selesai INTEGER, prioritas TEXT
);
CREATE TABLE IF NOT EXISTS run_unserved (
    run_id INTEGER, tanggal TEXT, node_id INTEGER, nama TEXT, kg REAL, prioritas TEXT
);
CREATE TABLE IF NOT EXISTS eksisting (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tanggal TEXT, kendaraan TEXT, driver TEXT, urutan INTEGER,
    node_id INTEGER, nama TEXT, kg REAL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    waktu TEXT, aksi TEXT, entitas TEXT, ref TEXT, detail TEXT
);
CREATE INDEX IF NOT EXISTS ix_stops_run ON run_stops(run_id, tanggal);
CREATE INDEX IF NOT EXISTS ix_trips_run ON run_trips(run_id, tanggal);
CREATE INDEX IF NOT EXISTS ix_eks_tgl ON eksisting(tanggal);
"""

DEFAULT_PARAMS = {
    "layanan_menit": "15",
    "jam_mulai": "08:00",
    "jam_selesai": "17:00",
    "bongkar_menit": "30",
    "penalti_per_kg": "50",
    "biaya_trip_km": "5",
    "time_limit": "60",
    "faktor_jalan": "1.3",
    "kecepatan_kmj": "20",
}


def connect():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


def init_db():
    con = connect()
    con.executescript(SCHEMA)
    for k, v in DEFAULT_PARAMS.items():
        con.execute("INSERT OR IGNORE INTO params(key, value) VALUES (?, ?)", (k, v))
    con.commit()
    con.close()


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def rows(sql, args=()):
    con = connect()
    out = [dict(r) for r in con.execute(sql, args).fetchall()]
    con.close()
    return out


def one(sql, args=()):
    r = rows(sql, args)
    return r[0] if r else None


def execute(sql, args=()):
    con = connect()
    cur = con.execute(sql, args)
    con.commit()
    last = cur.lastrowid
    con.close()
    return last


def audit(aksi, entitas, ref, detail=None):
    execute(
        "INSERT INTO audit_log(waktu, aksi, entitas, ref, detail) VALUES (?,?,?,?,?)",
        (now(), aksi, entitas, str(ref), json.dumps(detail, ensure_ascii=False, default=str) if detail else None),
    )


def get_params():
    p = {r["key"]: r["value"] for r in rows("SELECT key, value FROM params")}
    for k, v in DEFAULT_PARAMS.items():
        p.setdefault(k, v)
    return p


def set_params(values):
    con = connect()
    for k, v in values.items():
        con.execute("INSERT OR REPLACE INTO params(key, value) VALUES (?, ?)", (k, str(v)))
    con.commit()
    con.close()


def load_matrix():
    """Matriks jarak (km) & waktu (menit) sebagai array persegi berindeks node_id."""
    con = connect()
    mx = con.execute("SELECT MAX(i) FROM matrix").fetchone()[0]
    if mx is None:
        con.close()
        return np.zeros((1, 1)), np.zeros((1, 1)), np.zeros((1, 1), dtype=bool)
    n = int(mx) + 1
    D = np.full((n, n), np.nan)
    T = np.full((n, n), np.nan)
    E = np.zeros((n, n), dtype=bool)
    data = con.execute("SELECT i, j, km, menit, estimasi FROM matrix").fetchall()
    con.close()
    arr = np.array([tuple(r) for r in data], dtype=float)
    ii = arr[:, 0].astype(int)
    jj = arr[:, 1].astype(int)
    D[ii, jj] = arr[:, 2]
    T[ii, jj] = arr[:, 3]
    E[ii, jj] = arr[:, 4] > 0
    return D, T, E
