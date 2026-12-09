"""Profil kemacetan jam sibuk: pengali waktu tempuh menurut jam keberangkatan.

Format teks: "06:30-09:00=1.35; 11:30-13:00=1.15; 16:00-19:00=1.45". Di luar rentang → 1,0.
Dipakai di simulasi jadwal (ETA dan KPI) dan, sebagai rata-rata jam operasional, di matriks waktu solver.
"""
import re

DEFAULT_PROFIL = "06:30-09:00=1.35; 11:30-13:00=1.15; 16:00-19:00=1.45"


def _m(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def parse(text):
    out = []
    for part in re.split(r"[;\n]+", text or ""):
        m = re.match(r"\s*(\d{1,2}[:.]\d{2})\s*-\s*(\d{1,2}[:.]\d{2})\s*=\s*([\d.,]+)\s*$", part)
        if m:
            a, b = _m(m.group(1).replace(".", ":")), _m(m.group(2).replace(".", ":"))
            f = float(m.group(3).replace(",", "."))
            if a < b and 0.3 <= f <= 5:
                out.append((a, b, f))
    return out


def factor_at(minute, profil):
    for a, b, f in profil or ():
        if a <= minute < b:
            return f
    return 1.0


def avg_factor(start, end, profil):
    """Rata-rata pengali selama jam operasional (untuk matriks statis solver)."""
    if not profil or end <= start:
        return 1.0
    return sum(factor_at(t, profil) for t in range(int(start), int(end))) / (end - start)


def to_text(profil):
    return "; ".join(f"{a // 60:02d}:{a % 60:02d}-{b // 60:02d}:{b % 60:02d}={f:g}" for a, b, f in profil)
