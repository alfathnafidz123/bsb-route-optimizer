"""Aturan menerjemahkan kolom teks master BSU menjadi parameter model."""
import re

HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
HARI_IDX = {h.lower(): i for i, h in enumerate(HARI)}
HARI_IDX["seni"] = 0  # salah ketik yang sering muncul
WORKDAYS = [0, 1, 2, 3, 4, 5]  # Senin–Sabtu

GROUPS = ["Bulanan", "HWS Kondisional", "2 Minggu", "Mingguan", "3 Minggu", "Lapak"]
GROUP_COLOR = {
    "Mingguan": "#0F766E", "2 Minggu": "#2563EB", "3 Minggu": "#7C3AED",
    "Bulanan": "#16A34A", "HWS Kondisional": "#D97706", "Lapak": "#BE185D", "Depot": "#111827",
}


def group(kategori, catatan=""):
    """Frekuensi utama. Kategori gabungan → frekuensi tersering yang disebut."""
    k = f"{kategori or ''}".lower()
    c = f"{catatan or ''}".lower()
    if "depot" in k:
        return "Depot"
    if "mingguan" in k or "1x/minggu" in k or "setiap " in c or "1 minggu sekali" in c:
        return "Mingguan"
    if "2 minggu" in k or "2 minggu" in c:
        return "2 Minggu"
    if "3 minggu" in k or "3 minggu" in c:
        return "3 Minggu"
    if "lapak" in k:
        return "Lapak"
    if is_optional(kategori):
        return "HWS Kondisional"
    return "Bulanan"


def is_optional(kategori):
    """HWS kondisional/sesuai permintaan dan individu fleksibel = opsional."""
    k = f"{kategori or ''}".lower()
    rest = k.replace("individu rutin bulanan", "")
    if "kondisional" in k or "sesuai permintaan" in k:
        return not any(w in rest for w in ("mingguan", "2 minggu", "3 minggu", "bsu rutin", "lapak"))
    if "fleksibel" in k and "individu" in k:
        return True
    return False


def allowed_weekdays(hari):
    """'Senin, Rabu' → [0, 2]; 'Senin - Sabtu' → semua; 'Fleksibel' → Senin–Sabtu."""
    h = f"{hari or ''}".lower()
    if not h or "fleksibel" in h:
        return list(WORKDAYS)
    m = re.search(r"(\w+)\s*(?:-|sd|s/d|sampai)\s*(\w+)", h)
    if m and m.group(1) in HARI_IDX and m.group(2) in HARI_IDX:
        a, b = HARI_IDX[m.group(1)], HARI_IDX[m.group(2)]
        return [d for d in range(a, b + 1) if d in WORKDAYS] or list(WORKDAYS)
    days = sorted({HARI_IDX[w] for w in re.findall(r"[a-z]+", h) if w in HARI_IDX})
    days = [d for d in days if d in WORKDAYS]
    return days or list(WORKDAYS)


def fixed_week(catatan):
    m = re.search(r"minggu ke\s*(\d)", f"{catatan or ''}".lower())
    return int(m.group(1)) if m else None


def visits_per_month(grp, n_weeks):
    """Jendela minggu (1-based, inklusif) untuk tiap kunjungan dalam satu bulan."""
    if grp == "Mingguan":
        return [(w, w) for w in range(1, n_weeks + 1)]
    if grp == "2 Minggu":
        return [(1, 2), (3, n_weeks)]
    if grp == "3 Minggu":
        return [(1, 3)] + ([(4, n_weeks)] if n_weeks >= 5 else [])
    return [(1, n_weeks)]
