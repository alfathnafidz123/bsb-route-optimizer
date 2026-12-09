"""Impor dan ekspor Excel sesuai template MASTER_DATA_BANK_SAMPAH_BERSINAR.xlsx."""
import datetime as dt
import io
import re

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

SHEET_MASTER = "Master Data BSU"
SHEET_JARAK = "Matriks Jarak (KM)"
SHEET_WAKTU = "Waktu Tempuh (Menit)"
# Nama sheet lain yang juga diterima saat impor (versi file sebelumnya).
SHEET_WAKTU_ALIAS = ["Waktu Tempuh (Menit)", "Matriks Waktu (Menit)", "Matriks Waktu Tempuh (Menit)"]

MASTER_COLS = [
    ("node_id", "Node ID"),
    ("nama", "Nama BSU / Instansi"),
    ("kode", "Kode Customer"),
    ("alamat", "Alamat / Link Google Maps"),
    ("lat", "Latitude"),
    ("lng", "Longitude"),
    ("kontak", "No. Telepon / Kontak"),
    ("demand", "Estimasi Demand / Trip (Kg)"),
    ("kategori", "Kategori / Frekuensi"),
    ("hari", "Hari Penjemputan"),
    ("jam_mulai", "Jam Mulai"),
    ("jam_selesai", "Jam Selesai"),
    ("catatan", "Catatan Khusus"),
    ("layanan_menit", "Waktu Pelayanan (Menit)"),
    ("muatan_acuan", "Muatan Acuan Sep (Kg)"),
    ("sumber_muatan", "Sumber Muatan Acuan"),
]
OPTIONAL_COLS = {"layanan_menit", "muatan_acuan", "sumber_muatan"}
# Alias judul kolom (dibandingkan tanpa spasi/tanda baca, huruf kecil).
COL_ALIAS = {
    "demand": ["estimasidemandtripkg", "estimasidemandkg", "demandkg", "estimasidemand"],
    "kategori": ["kategorifrekuensi", "kategori"],
    "hari": ["haripenjemputan", "harijemput"],
    "layanan_menit": ["waktupelayananmenit", "waktulayananmenit", "servicetimemenit"],
    "muatan_acuan": ["muatanacuansepkg", "muatanacuankg"],
}


def _key(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())

LAT_RANGE = (-7.30, -6.60)
LNG_RANGE = (107.20, 108.00)
GREEN = "166534"


def _id(x):
    return f"{x:,.0f}".replace(",", ".")


def _open_excel(path):
    """Baca seluruh file ke memori lalu tutup, agar file tidak terkunci (penting di Windows)."""
    with open(path, "rb") as f:
        return pd.ExcelFile(io.BytesIO(f.read()))


def norm_time(v, default):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return default
    if isinstance(v, (dt.time, dt.datetime)):
        return f"{v.hour:02d}:{v.minute:02d}"
    s = str(v).strip().replace(".", ":")
    m = re.match(r"^(\d{1,2}):(\d{2})", s)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        return None
    return f"{h:02d}:{mi:02d}"


def to_min(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def _clean(v):
    if v is None:
        return None
    if isinstance(v, float) and np.isnan(v):
        return None
    s = str(v).strip()
    return None if s in ("", "nan", "None") else s


def _find_header(raw, first_cell):
    for i in range(min(15, len(raw))):
        if str(raw.iat[i, 0]).strip().lower() == first_cell.lower():
            return i
    raise ValueError(f"Baris header '{first_cell}' tidak ditemukan")


def _read_matrix(raw, ids_expected):
    """Baca sheet matriks; perbaiki otomatis kolom yang bergeser satu baris."""
    h = _find_header(raw, "Node ID")
    header = raw.iloc[h]
    ncol = raw.shape[1]
    labels = {}
    shifted = []
    for c in range(2, ncol):
        lab = header.iat[c]
        if isinstance(lab, str) and lab.strip().upper().startswith("N"):
            labels[c] = lab.strip().upper()
        else:
            below = raw.iat[h + 1, c] if h + 1 < len(raw) else None
            if isinstance(below, str) and below.strip().upper().startswith("N"):
                labels[c] = below.strip().upper()
                shifted.append(c)
    body = raw.iloc[h + 1:]
    row_ids = []
    for v in body.iloc[:, 0]:
        try:
            row_ids.append(int(float(v)))
        except (TypeError, ValueError):
            row_ids.append(None)
    col_ids = {c: int(lab[1:]) for c, lab in labels.items() if lab[1:].isdigit()}
    n_rows = sum(1 for r in row_ids if r is not None)
    ids = [r for r in row_ids if r is not None]
    M = np.full((len(ids), len(ids)), np.nan)
    pos = {nid: k for k, nid in enumerate(ids)}
    data_rows = [i for i, r in enumerate(row_ids) if r is not None]
    for c, cid in col_ids.items():
        if cid not in pos:
            continue
        off = 1 if c in shifted else 0
        for i in data_rows:
            src = i + off
            if src >= len(body):
                continue
            v = pd.to_numeric(body.iat[src, c], errors="coerce")
            M[pos[row_ids[i]], pos[cid]] = v
    info = {"shifted_cols": len(shifted), "n": n_rows,
            "shift_from": labels[shifted[0]] if shifted else None,
            "shift_to": labels[shifted[-1]] if shifted else None}
    return ids, M, info


def parse_master(path, capacity=1000):
    """Kembalikan dict: rows (list dict), ids, km, menit, issues, errors."""
    xl = _open_excel(path)
    sheet_waktu = next((s for s in SHEET_WAKTU_ALIAS if s in xl.sheet_names), None)
    for s in (SHEET_MASTER, SHEET_JARAK):
        if s not in xl.sheet_names:
            raise ValueError(f"Sheet '{s}' tidak ada. Gunakan template yang disediakan.")
    if not sheet_waktu:
        raise ValueError("Sheet waktu tempuh ('Waktu Tempuh (Menit)') tidak ada. Gunakan template yang disediakan.")
    raw = pd.read_excel(xl, sheet_name=SHEET_MASTER, header=None)
    h = _find_header(raw, "Node ID")
    # Kolom dicari berdasarkan judul (bukan posisi), agar kolom tambahan di file tidak mengganggu.
    heads = {_key(v): i for i, v in enumerate(raw.iloc[h].tolist()) if isinstance(v, str)}
    col_idx = {}
    for k, label in MASTER_COLS:
        for cand in [_key(label)] + COL_ALIAS.get(k, []):
            if cand in heads:
                col_idx[k] = heads[cand]
                break
    missing = [label for k, label in MASTER_COLS if k not in col_idx and k not in OPTIONAL_COLS]
    if missing:
        raise ValueError("Kolom tidak ditemukan di sheet Master Data BSU: " + ", ".join(missing))
    body = raw.iloc[h + 1:].reset_index(drop=True)
    df = pd.DataFrame({k: (body.iloc[:, col_idx[k]] if k in col_idx else np.nan) for k, _ in MASTER_COLS})
    df = df[df["node_id"].notna() | df["nama"].notna()]

    rows, errors, issues = [], [], []
    seen_ids, seen_kode, seen_nama = set(), {}, {}
    for i, r in df.iterrows():
        excel_row = h + 2 + i
        err = []
        try:
            nid = int(float(r["node_id"]))
        except (TypeError, ValueError):
            errors.append((excel_row, "Node ID kosong atau bukan angka"))
            continue
        nama = _clean(r["nama"])
        if not nama:
            err.append("Nama kosong")
        lat = pd.to_numeric(r["lat"], errors="coerce")
        lng = pd.to_numeric(r["lng"], errors="coerce")
        if np.isnan(lat) or np.isnan(lng):
            err.append("Koordinat kosong")
        elif not (LAT_RANGE[0] <= lat <= LAT_RANGE[1] and LNG_RANGE[0] <= lng <= LNG_RANGE[1]):
            err.append("Koordinat di luar Bandung Raya")
        demand = pd.to_numeric(r["demand"], errors="coerce")
        demand = 0.0 if np.isnan(demand) else float(demand)
        if nid != 0 and demand <= 0:
            err.append("Demand harus > 0")
        jm = norm_time(r["jam_mulai"], "08:00")
        js = norm_time(r["jam_selesai"], "16:00")
        if jm is None or js is None:
            err.append("Format jam salah (HH:MM)")
        elif to_min(jm) >= to_min(js):
            err.append("Jam mulai harus lebih awal dari jam selesai")
        if nid in seen_ids:
            err.append("Node ID ganda")
        if err:
            errors.append((excel_row, "; ".join(err)))
            continue
        seen_ids.add(nid)
        kode = _clean(r["kode"])
        if kode and kode != "-":
            seen_kode.setdefault(kode, []).append(nid)
        seen_nama.setdefault(nama.upper().split("(")[0].strip(), []).append(nid)
        if nid != 0 and demand > capacity:
            issues.append(f"{nama} (N{nid}): demand {_id(demand)} kg melebihi kapasitas {_id(capacity)} kg; akan dipecah menjadi beberapa kunjungan")
        lay = pd.to_numeric(r["layanan_menit"], errors="coerce")
        acu = pd.to_numeric(r["muatan_acuan"], errors="coerce")
        rows.append({
            "layanan_menit": None if np.isnan(lay) else float(lay),
            "muatan_acuan": None if np.isnan(acu) else float(acu),
            "sumber_muatan": _clean(r["sumber_muatan"]),
            "node_id": nid, "nama": nama, "kode": kode, "alamat": _clean(r["alamat"]),
            "lat": float(lat), "lng": float(lng), "kontak": _clean(r["kontak"]),
            "demand": demand, "kategori": _clean(r["kategori"]) or "", "hari": _clean(r["hari"]) or "Fleksibel / Rute Wilayah",
            "jam_mulai": jm, "jam_selesai": js, "catatan": _clean(r["catatan"]) or "-",
            "is_depot": 1 if nid == 0 else 0,
        })
    for k, nids in seen_kode.items():
        if len(nids) > 1:
            issues.append(f"Kode customer {k} dipakai {len(nids)} BSU (N{', N'.join(map(str, nids))})")
    for k, nids in seen_nama.items():
        if len(nids) > 1:
            issues.append(f"Nama mirip '{k}' tercatat {len(nids)} kali (N{', N'.join(map(str, nids))})")
    if 0 not in seen_ids:
        errors.append((0, "Depot (Node ID 0) tidak ada"))

    ids_j, KM, info_j = _read_matrix(pd.read_excel(xl, sheet_name=SHEET_JARAK, header=None), seen_ids)
    ids_w, MN, info_w = _read_matrix(pd.read_excel(xl, sheet_name=sheet_waktu, header=None), seen_ids)
    if "Matriks Waktu Total" in xl.sheet_names:
        issues.append(f"Waktu tempuh dibaca dari sheet '{sheet_waktu}'. Sheet 'Matriks Waktu Total' tidak dipakai karena "
                      "sudah memuat waktu pelayanan (dihitung terpisah per BSU).")
    for name, info in (("Matriks Jarak", info_j), ("Matriks Waktu", info_w)):
        if info["shifted_cols"]:
            issues.insert(0, f"{name}: kolom {info['shift_from']}–{info['shift_to']} bergeser satu baris; sudah diperbaiki otomatis")
    if ids_j != ids_w:
        errors.append((0, "Urutan Node ID di Matriks Jarak dan Matriks Waktu berbeda"))
    missing = sorted(seen_ids - set(ids_j))
    if missing:
        issues.append(f"{len(missing)} BSU belum ada di matriks (N{', N'.join(map(str, missing[:10]))}{'…' if len(missing) > 10 else ''}); jarak/waktu akan diestimasi")
    nan_j = int(np.isnan(KM).sum())
    nan_w = int(np.isnan(MN).sum())
    if nan_j or nan_w:
        issues.append(f"Sel kosong di matriks: jarak {nan_j}, waktu {nan_w}")
    return {"rows": rows, "errors": errors, "issues": issues, "ids": ids_j,
            "km": KM, "menit": MN}


def parse_jadwal(path):
    """Jadwal driver (sheet JADWAL): tanggal, driver, armada, BSU, kode, realisasi kg."""
    xl = _open_excel(path)
    sheet = "JADWAL" if "JADWAL" in xl.sheet_names else xl.sheet_names[0]
    raw = pd.read_excel(xl, sheet_name=sheet, header=None)
    h = None
    for i in range(min(10, len(raw))):
        vals = [str(v).strip().upper() for v in raw.iloc[i].tolist()]
        if "TANGGAL" in vals and "ARMADA" in vals:
            h = i
            break
    if h is None:
        raise ValueError("Header jadwal (TANGGAL, ARMADA, BSU/INSTANSI) tidak ditemukan")
    cols = [str(v).strip().upper() for v in raw.iloc[h].tolist()]

    def ci(name):
        for k, c in enumerate(cols):
            if c == name:
                return k
        return None
    c_tgl, c_drv, c_arm = ci("TANGGAL"), ci("DRIVER"), ci("ARMADA")
    c_bsu, c_kode, c_kg = ci("BSU/INSTANSI"), ci("KODE"), ci("REALISASI KG")
    out = []
    for i in range(h + 1, len(raw)):
        r = raw.iloc[i]
        bsu = r.iat[c_bsu] if c_bsu is not None else None
        tgl = r.iat[c_tgl]
        if bsu is None or (isinstance(bsu, float) and np.isnan(bsu)) or pd.isna(tgl):
            continue
        try:
            tgl = pd.to_datetime(tgl).date().isoformat()
        except (ValueError, TypeError):
            continue
        kg = pd.to_numeric(r.iat[c_kg], errors="coerce") if c_kg is not None else np.nan
        out.append({"tanggal": tgl, "driver": str(r.iat[c_drv]).strip() if c_drv is not None else "",
                    "armada": str(r.iat[c_arm]).strip(), "nama": str(bsu).strip(),
                    "kode": None if c_kode is None or pd.isna(r.iat[c_kode]) else str(r.iat[c_kode]).strip(),
                    "kg": None if np.isnan(kg) else float(kg)})
    return out


# ---------------------------------------------------------------- ekspor
def _title(ws, text, ncols):
    ws.cell(row=1, column=1, value=text).font = Font(bold=True, size=13, color=GREEN)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=min(ncols, 8))


def _header(ws, row, names):
    fill = PatternFill("solid", fgColor=GREEN)
    for c, n in enumerate(names, 1):
        cell = ws.cell(row=row, column=c, value=n)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def write_master(path, bsu_rows, ids=None, km=None, menit=None, template=False):
    """Tulis file master (format template). Mode write-only/streaming: hemat memori untuk matriks besar."""
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.formatting.rule import ColorScaleRule, CellIsRule
    wb = Workbook(write_only=True)
    fill = PatternFill("solid", fgColor=GREEN)

    def title_row(ws, text):
        c = WriteOnlyCell(ws, value=text)
        c.font = Font(bold=True, size=13, color=GREEN)
        ws.append([c])
        ws.append([])

    def header_row(ws, names):
        row = []
        for n in names:
            c = WriteOnlyCell(ws, value=n)
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = fill
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            row.append(c)
        ws.append(row)

    ws = wb.create_sheet(SHEET_MASTER)
    for c, w in enumerate([9, 38, 14, 36, 12, 12, 18, 14, 34, 24, 10, 10, 30, 12, 12, 26], 1):
        ws.column_dimensions[get_column_letter(c)].width = w
    ws.freeze_panes = "C4"
    title_row(ws, "MASTER DATA ALL BANK SAMPAH UNIT (BSU) - BANK SAMPAH BERSINAR")
    header_row(ws, [h for _, h in MASTER_COLS])
    for b in bsu_rows:
        ws.append([b.get(k) for k, _ in MASTER_COLS])

    names = {b["node_id"]: b["nama"] for b in bsu_rows}
    mids = ids if ids is not None else [b["node_id"] for b in bsu_rows]
    for title, M, label in ((SHEET_JARAK, km, "MATRIKS JARAK ANTAR NODE (KM)"),
                            (SHEET_WAKTU, menit, "MATRIKS WAKTU TEMPUH ANTAR NODE (MENIT)")):
        w2 = wb.create_sheet(title)
        w2.column_dimensions["B"].width = 34
        w2.freeze_panes = "C4"
        vmax = None
        if M is not None and len(mids):
            sub = np.asarray(M[:len(mids), :len(mids)], dtype=float)
            if np.isfinite(sub).any():
                vmax = float(np.nanmax(sub))
        if vmax:
            satuan = "km" if M is km else "menit"
            kata = "jauh" if satuan == "km" else "lama"
            label = f"{label}  -  Makin gelap = makin {kata} (maks. {vmax:.1f} {satuan})".replace(f"{vmax:.1f}", f"{vmax:.1f}".replace(".", ","))
            # Heatmap hijau (sama dengan Matrix Viewer): putih -> hijau tua, teks putih di sel gelap.
            last = get_column_letter(2 + len(mids))
            rng = f"C4:{last}{3 + len(mids)}"
            w2.conditional_formatting.add(rng, ColorScaleRule(
                start_type="num", start_value=0, start_color="FFFFFF",
                end_type="num", end_value=vmax, end_color="15803D"))
            w2.conditional_formatting.add(rng, CellIsRule(
                operator="greaterThan", formula=[str(round(vmax * 0.65, 2))], font=Font(color="FFFFFF")))
        title_row(w2, label)
        header_row(w2, ["Node ID", "Nama BSU / Instansi"] + [f"N{i}" for i in mids])
        for r, a in enumerate(mids):
            vals = []
            if M is not None:
                row = np.round(M[r, :len(mids)].astype(float), 2)
                vals = [None if v != v else float(v) for v in row.tolist()]
            w2.append([a, names.get(a, "")] + vals)
    if template:
        p = wb.create_sheet("Petunjuk")
        p.column_dimensions["A"].width = 110
        lines = [
            "PETUNJUK PENGISIAN TEMPLATE",
            "1. Jangan mengubah nama sheet dan urutan kolom. Header ada di baris 3, data mulai baris 4.",
            "2. Node ID 0 wajib diisi sebagai Depot Pusat. Node ID harus unik dan berupa angka.",
            "3. Latitude/Longitude dalam derajat desimal (contoh -6.9818 dan 107.6322).",
            "4. Estimasi Demand dalam kg per kunjungan; harus lebih dari 0.",
            "5. Kategori / Frekuensi: Rutin Mingguan (1x/Minggu), Rutin 2 Minggu Sekali, Rutin 3 Minggu Sekali,",
            "   Rutin Bulanan (1x/Bulan), HWS Kondisional / Sesuai Permintaan, Lapak / Mitra Rutin, dst.",
            "6. Hari Penjemputan: nama hari dipisah koma (Senin, Rabu) atau 'Fleksibel / Rute Wilayah'.",
            "7. Jam Mulai dan Jam Selesai dalam format HH:MM.",
            "8. Matriks: baris dan kolom N<Node ID> harus memuat semua Node ID di Master Data, termasuk N0.",
            "9. Waktu Pelayanan (menit) per BSU opsional; bila kosong dipakai nilai default di aplikasi.",
            "10. Sheet 'Waktu Tempuh (Menit)' berisi waktu perjalanan saja (tanpa waktu pelayanan).",
        ]
        for i, t in enumerate(lines, 1):
            c = WriteOnlyCell(p, value=t)
            c.font = Font(bold=(i == 1))
            p.append([c])
    wb.save(path)
