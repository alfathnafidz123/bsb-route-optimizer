"""Akses SQLite sederhana (tanpa ORM) untuk aplikasi optimasi rute."""
import json
import sqlite3
import threading
from datetime import datetime

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS bsu (
    node_id      INTEGER PRIMARY KEY,
    nama         TEXT NOT NULL,
    kode         TEXT,
    alamat       TEXT,
    lat          REAL,
    lng          REAL,
    kontak       TEXT,
    demand       REAL DEFAULT 0,
    kategori     TEXT,
    hari         TEXT,
    jam_mulai    TEXT DEFAULT '08:00',
    jam_selesai  TEXT DEFAULT '16:00',
    catatan      TEXT,
    aktif        INTEGER DEFAULT 1,
    is_depot     INTEGER DEFAULT 0,
    updated_at   TEXT
);
CREATE TABLE IF NOT EXISTS matrix (
    from_id  INTEGER NOT NULL,
    to_id    INTEGER NOT NULL,
    km       REAL NOT NULL,
    menit    REAL NOT NULL,
    estimasi INTEGER DEFAULT 0,
    PRIMARY KEY (from_id, to_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS kendaraan (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    nopol     TEXT NOT NULL,
    jenis     TEXT,
    kapasitas REAL DEFAULT 1000,
    maks_trip INTEGER DEFAULT 2,
    status    TEXT DEFAULT 'Aktif'
);
CREATE TABLE IF NOT EXISTS setting (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS baseline (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    tanggal TEXT NOT NULL,
    armada  TEXT,
    driver  TEXT,
    node_id INTEGER,
    nama    TEXT,
    urutan  INTEGER,
    kg      REAL
);
CREATE TABLE IF NOT EXISTS run (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created    TEXT,
    nama       TEXT,
    tipe       TEXT,
    params     TEXT,
    status     TEXT,
    progress   REAL DEFAULT 0,
    message    TEXT,
    objective  REAL,
    durasi     REAL,
    n_wajib    INTEGER DEFAULT 0,
    n_opsional INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS run_stop (
    run_id    INTEGER,
    tanggal   TEXT,
    kendaraan TEXT,
    trip      INTEGER,
    urutan    INTEGER,
    node_id   INTEGER,
    kg        REAL,
    wajib     INTEGER
);
CREATE INDEX IF NOT EXISTS ix_run_stop ON run_stop(run_id, tanggal);
CREATE TABLE IF NOT EXISTS run_unserved (
    run_id  INTEGER,
    periode TEXT,
    node_id INTEGER,
    kg      REAL,
    wajib   INTEGER
);
CREATE TABLE IF NOT EXISTS road_cache (
    key     TEXT PRIMARY KEY,
    payload TEXT,
    created TEXT
);
CREATE TABLE IF NOT EXISTS audit (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    waktu  TEXT,
    aksi   TEXT,
    entitas TEXT,
    detail TEXT
);
"""

DEFAULT_SETTINGS = {
    "layanan_menit": "15",
    "jam_mulai": "08:00",
    "jam_selesai": "17:00",
    "bongkar_menit": "30",
    "penalti_opsional": "200",
    "faktor_jalan": "1.3",
    "kecepatan_kmj": "20",
    "lalin_aktif": "1",
    "lalin_profil": "06:30-09:00=1.35; 11:30-13:00=1.15; 16:00-19:00=1.45",
}

DEFAULT_KENDARAAN = [
    ("D 8534 ZJ", "Granmax Putih", 1000, 2, "Aktif"),
    ("D 8418 ZA", "Granmax Hitam", 1000, 2, "Aktif"),
    ("D 8978 VO", "Granmax Putih", 1000, 2, "Aktif"),
    ("UNIT-4", "Granmax (unit ke-4)", 1000, 2, "Cadangan"),
]

_lock = threading.Lock()


def connect(path):
    con = sqlite3.connect(path, timeout=30, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None):
    con = g.pop("db", None)
    if con is not None:
        con.close()


def init_db(path):
    con = connect(path)
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(bsu)")}
    for c, t in (("layanan_menit", "REAL"), ("muatan_acuan", "REAL"), ("sumber_muatan", "TEXT")):
        if c not in cols:
            con.execute(f"ALTER TABLE bsu ADD COLUMN {c} {t}")
    for k, v in DEFAULT_SETTINGS.items():
        con.execute("INSERT OR IGNORE INTO setting(key, value) VALUES (?, ?)", (k, v))
    if con.execute("SELECT COUNT(*) FROM kendaraan").fetchone()[0] == 0:
        con.executemany(
            "INSERT INTO kendaraan(nopol, jenis, kapasitas, maks_trip, status) VALUES (?,?,?,?,?)",
            DEFAULT_KENDARAAN,
        )
    # Run yang tertinggal berstatus berjalan (server dimatikan saat optimasi) ditandai gagal.
    con.execute("UPDATE run SET status='gagal', message='Terhenti karena server dimulai ulang' "
                "WHERE status IN ('antre','berjalan')")
    con.commit()
    con.close()


def settings(con):
    return {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM setting")}


def audit(con, aksi, entitas, detail=None):
    con.execute(
        "INSERT INTO audit(waktu, aksi, entitas, detail) VALUES (?,?,?,?)",
        (datetime.now().isoformat(timespec="seconds"), aksi, entitas,
         json.dumps(detail, ensure_ascii=False, default=str) if detail is not None else None),
    )
