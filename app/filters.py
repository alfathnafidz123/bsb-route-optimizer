"""Filter Jinja untuk format angka Indonesia dan waktu."""
import math
from datetime import date

from .services.rules import HARI

BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September",
         "Oktober", "November", "Desember"]


def num(x, dec=0):
    if x is None:
        return "—"
    try:
        x = float(x)
    except (TypeError, ValueError):
        return str(x)
    if math.isnan(x):
        return "—"
    s = f"{x:,.{dec}f}"
    return s.replace(",", "#").replace(".", ",").replace("#", ".")


def hhmm(m):
    if m is None:
        return "—"
    m = int(round(float(m)))
    return f"{m // 60:02d}:{m % 60:02d}"


def tgl_panjang(s):
    if not s:
        return ""
    d = date.fromisoformat(str(s)[:10])
    return f"{HARI[d.weekday()]}, {d.day} {BULAN[d.month - 1]} {d.year}"


def tgl_pendek(s):
    d = date.fromisoformat(str(s)[:10])
    return f"{HARI[d.weekday()][:3]}, {d.day} {BULAN[d.month - 1][:3]}"


def register(app):
    app.jinja_env.filters["num"] = num
    app.jinja_env.filters["hhmm"] = hhmm
    app.jinja_env.filters["tgl"] = tgl_panjang
    app.jinja_env.filters["tglp"] = tgl_pendek
    app.jinja_env.globals["BULAN"] = BULAN
