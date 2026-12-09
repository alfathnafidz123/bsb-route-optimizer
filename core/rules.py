"""Aturan penerjemahan data master menjadi input model.

Semua aturan di sini mengikuti bagian 6 dokumen analisis:
- Frekuensi dari kategori/catatan (mingguan, 2 minggu, 3 minggu, bulanan, per N hari).
- Hari yang diizinkan dari kolom Hari Penjemputan ("Fleksibel" = Senin-Sabtu).
- "MINGGU KE n" pada catatan membatasi kunjungan ke minggu ke-n bulan itu.
- Prioritas: HWS Kondisional / Individu Fleksibel = optional, lainnya mandatory.
"""
import calendar
import re
from datetime import date, timedelta

import numpy as np

HARI = ["senin", "selasa", "rabu", "kamis", "jumat", "sabtu", "minggu"]
HARI_KERJA = [0, 1, 2, 3, 4, 5]  # Senin-Sabtu


def hm(s, default=0):
    try:
        a, b = str(s).strip().replace(".", ":").split(":")[:2]
        return int(a) * 60 + int(b)
    except Exception:
        return default


def fmt_hm(m):
    m = int(round(m))
    return f"{m // 60:02d}:{m % 60:02d}"


def interval_hari(kategori, catatan):
    """Jarak antar-kunjungan dalam hari (7, 14, 21, 30, atau N)."""
    teks = f"{kategori or ''} | {catatan or ''}".lower()
    m = re.search(r"per\s*(\d+)\s*hari", teks)
    if m:
        return int(m.group(1))
    if "mingguan" in teks or "1 minggu sekali" in teks or "setiap senin" in teks or "setiap selasa" in teks \
            or "setiap sabtu" in teks or re.search(r"setiap (rabu|kamis|jumat)", teks):
        if "2 minggu" not in teks and "3 minggu" not in teks:
            return 7
    if "2 minggu" in teks:
        return 14
    if "3 minggu" in teks:
        return 21
    return 30


def frekuensi_bulanan(kategori, catatan):
    iv = interval_hari(kategori, catatan)
    return {7: 4, 14: 2, 21: 1, 30: 1}.get(iv, max(1, round(30 / iv)))


def label_frekuensi(kategori, catatan=None):
    k = str(kategori or "")
    if "Depot" in k:
        return "Depot"
    if "Lapak" in k:
        return "Lapak"
    if prioritas(kategori) == "optional":
        return "HWS Kondisional"
    iv = interval_hari(kategori, catatan)
    return {7: "Mingguan", 14: "2 Minggu", 21: "3 Minggu"}.get(iv, "Bulanan")


def prioritas(kategori):
    k = str(kategori or "")
    rest = k.replace("Individu Rutin Bulanan", "")
    if "Kondisional" in k and "Rutin" not in rest and "Langganan" not in rest:
        return "optional"
    if "Fleksibel" in k and "BSU Rutin" not in k:
        return "optional"
    return "mandatory"


def hari_diizinkan(hari):
    """Daftar indeks hari (0=Senin) yang diizinkan."""
    t = str(hari or "").lower()
    if not t or "fleksibel" in t or t in ("-", "nan"):
        return list(HARI_KERJA)
    m = re.search(r"(senin|selasa|rabu|kamis|jumat|sabtu|minggu)\s*(-|sd|s/d|sampai)\s*(senin|selasa|rabu|kamis|jumat|sabtu|minggu)", t)
    if m:
        a, b = HARI.index(m.group(1)), HARI.index(m.group(3))
        out = list(range(a, b + 1))
    else:
        out = [i for i, h in enumerate(HARI) if h in t or h[:4] in t]
    out = [d for d in out if d in HARI_KERJA] or ([5] if 6 in out else list(HARI_KERJA))
    return sorted(set(out))


def minggu_ke(catatan):
    m = re.findall(r"minggu\s*ke\s*(\d)", str(catatan or "").lower())
    return sorted({int(x) for x in m}) or None


def hari_kerja_bulan(year, month):
    n = calendar.monthrange(year, month)[1]
    return [date(year, month, d) for d in range(1, n + 1) if date(year, month, d).weekday() in HARI_KERJA]


def kunjungan_bulan(bsu, year, month):
    """Daftar kunjungan (list tanggal yang diizinkan) untuk satu BSU dalam satu bulan."""
    days = hari_kerja_bulan(year, month)
    allowed = set(hari_diizinkan(bsu.get("hari")))
    cand = [d for d in days if d.weekday() in allowed]
    mk = minggu_ke(bsu.get("catatan"))
    if mk:
        c2 = [d for d in cand if (d.day - 1) // 7 + 1 in mk]
        cand = c2 or cand
    if not cand:
        return []
    f = min(frekuensi_bulanan(bsu.get("kategori"), bsu.get("catatan")), len(cand))
    return [list(ch) for ch in np.array_split(np.array(cand, dtype=object), f) if len(ch)]


def bangun_request(bsu_list, mulai, selesai, kapasitas):
    """Service request untuk periode [mulai, selesai].

    Setiap kunjungan dimiliki periode yang memuat tanggal pertama jendelanya, sehingga
    menjalankan optimasi per minggu tidak menggandakan kunjungan.
    """
    reqs = []
    months = sorted({(d.year, d.month) for d in _range(mulai, selesai)})
    for b in bsu_list:
        if b.get("is_depot") or not b.get("aktif"):
            continue
        pr = prioritas(b.get("kategori"))
        for (y, m) in months:
            for k, ch in enumerate(kunjungan_bulan(b, y, m)):
                if not (mulai <= ch[0] <= selesai):
                    continue
                dates = [d for d in ch if mulai <= d <= selesai]
                kg = float(b.get("demand") or 0)
                parts = []
                while kg > kapasitas:
                    parts.append(kapasitas)
                    kg -= kapasitas
                parts.append(kg)
                for p in parts:
                    reqs.append(dict(node_id=b["node_id"], nama=b["nama"], kode=b.get("kode"), kg=round(p, 2),
                                     dates=[d.isoformat() for d in dates], prioritas=pr,
                                     tw=(hm(b.get("jam_mulai"), 480), hm(b.get("jam_selesai"), 960)),
                                     kunjungan_ke=k + 1))
    return reqs


def _range(a, b):
    d = a
    while d <= b:
        yield d
        d += timedelta(days=1)


def tanggal_kerja(mulai, selesai):
    return [d for d in _range(mulai, selesai) if d.weekday() in HARI_KERJA]
