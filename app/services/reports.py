"""Unduhan rekap: jadwal Excel, rute per kendaraan, dan laporan KPI PDF."""
import io
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ..filters import hhmm, num, tgl_panjang

GREEN = "166534"


def _hdr(ws, row, names, widths=None):
    for c, n in enumerate(names, 1):
        cell = ws.cell(row=row, column=c, value=n)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=GREEN)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for c, w in enumerate(widths or [], 1):
        ws.column_dimensions[get_column_letter(c)].width = w
    ws.freeze_panes = f"A{row + 1}"


def jadwal_xlsx(ev, bsu, days=None, title="Jadwal", unserved=None, ringkasan=False):
    wb = Workbook()
    ws = wb.active
    ws.title = "Jadwal"
    ws.cell(row=1, column=1, value=f"JADWAL PENJEMPUTAN HASIL OPTIMASI – BANK SAMPAH BERSINAR").font = Font(bold=True, size=13, color=GREEN)
    ws.cell(row=2, column=1, value=f"Dibuat {datetime.now():%d-%m-%Y %H:%M}")
    cols = ["TANGGAL", "ARMADA", "TRIP", "URUTAN", "BSU/INSTANSI", "KODE", "ALAMAT / LINK MAPS", "NO.TLP",
            "ESTIMASI TIBA", "TIME WINDOW", "ESTIMASI KG"]
    _hdr(ws, 4, cols, [12, 16, 7, 8, 36, 12, 40, 18, 12, 14, 12])
    r = 5
    for (tgl, veh), s in ev["sched"].items():
        if days and tgl not in days:
            continue
        for x in s["stops"]:
            b = bsu[x["node"]]
            ws.append([tgl, veh, x["trip"], x["urutan"], b["nama"], b["kode"], b["alamat"], b["kontak"],
                       hhmm(x["tiba"]), f'{b["jam_mulai"]}–{b["jam_selesai"]}', round(x["kg"], 1)])
            r += 1
    if ringkasan:
        w2 = wb.create_sheet("Ringkasan per hari")
        _hdr(w2, 1, ["TANGGAL", "KUNJUNGAN", "TRIP", "JARAK (KM)", "WAKTU (JAM)", "MUATAN (KG)"], [12, 12, 8, 12, 12, 14])
        for d in sorted(ev["per_day"]):
            v = ev["per_day"][d]
            w2.append([d, v["n"], v["trip"], round(v["km"], 2), round(v["jam"], 2), round(v["kg"], 1)])
        w2.append(["TOTAL", ev["n"], ev["trip"], round(ev["km"], 2), round(ev["jam"], 2), round(ev["kg"], 1)])
    if unserved is not None:
        w3 = wb.create_sheet("Tidak terlayani")
        _hdr(w3, 1, ["PERIODE", "NODE", "BSU/INSTANSI", "KG", "PRIORITAS"], [22, 8, 36, 10, 12])
        for u in unserved:
            w3.append([u["periode"], u["node_id"], bsu.get(u["node_id"], {}).get("nama"), round(u["kg"], 1),
                       "Wajib" if u["wajib"] else "Opsional"])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


HARI_ID = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]


def jadwal_periode_xlsx(ev, bsu, days, judul, minggu_of=None, unserved=None):
    """Jadwal rute satu periode (minggu/bulan): sheet Ringkasan + satu sheet per hari.

    Setiap sheet harian dikelompokkan per kendaraan dan trip (berangkat, kembali, jarak, muatan),
    lalu daftar kunjungan berurutan - siap dibagikan ke driver.
    """
    from datetime import date as _date
    wb = Workbook()
    ws = wb.active
    ws.title = "Ringkasan"
    bold = Font(bold=True)
    sub_fill = PatternFill("solid", fgColor="DCFCE7")
    wk_fill = PatternFill("solid", fgColor="F0FDF4")
    ws.cell(row=1, column=1, value=f"JADWAL RUTE HASIL OPTIMASI - {judul.upper()}").font = Font(bold=True, size=13, color=GREEN)
    ws.cell(row=2, column=1, value=f"Bank Sampah Bersinar · dibuat {datetime.now():%d-%m-%Y %H:%M} · rincian tiap hari ada di sheet per tanggal")
    cols = ["MINGGU KE", "HARI", "TANGGAL", "KENDARAAN", "TRIP", "KUNJUNGAN", "JARAK (KM)", "WAKTU (JAM)", "MUATAN (KG)", "SHEET"]
    _hdr(ws, 4, cols, [11, 10, 12, 30, 7, 11, 11, 11, 12, 20])
    tot = dict(n=0, trip=0, km=0.0, jam=0.0, kg=0.0)
    wk_tot = {}
    sheet_names = []
    for d in days:
        dd = _date.fromisoformat(d)
        name = f"{HARI_ID[dd.weekday()][:3]} {dd:%d-%m-%Y}"
        sheet_names.append(name)
        v = ev["per_day"].get(d)
        vehs = sorted({veh for (t, veh) in ev["sched"] if t == d})
        mk = minggu_of(dd) if minggu_of else ""
        row = [mk, HARI_ID[dd.weekday()], dd.strftime("%d-%m-%Y"), ", ".join(vehs) or "-",
               v["trip"] if v else 0, v["n"] if v else 0, round(v["km"], 2) if v else 0,
               round(v["jam"], 2) if v else 0, round(v["kg"], 1) if v else 0, name]
        ws.append(row)
        c = ws.cell(row=ws.max_row, column=10)
        c.hyperlink = f"#'{name}'!A1"
        c.font = Font(color="1D4ED8", underline="single")
        if v:
            for k in tot:
                tot[k] += v[k]
            w = wk_tot.setdefault(mk, dict(n=0, trip=0, km=0.0, jam=0.0, kg=0.0))
            for k in w:
                w[k] += v[k]
    if minggu_of and len(wk_tot) > 1:
        ws.append([])
        for mk, w in sorted(wk_tot.items()):
            ws.append([mk, "", "", f"Subtotal minggu ke-{mk}", w["trip"], w["n"], round(w["km"], 2), round(w["jam"], 2), round(w["kg"], 1)])
            for c in ws[ws.max_row]:
                c.fill = wk_fill
                c.font = bold
    ws.append(["", "", "", "TOTAL PERIODE", tot["trip"], tot["n"], round(tot["km"], 2), round(tot["jam"], 2), round(tot["kg"], 1)])
    for c in ws[ws.max_row]:
        c.font = bold
        c.fill = sub_fill

    det = ["TRIP", "URUTAN", "BSU/INSTANSI", "KODE", "ALAMAT / LINK MAPS", "NO.TLP", "ESTIMASI TIBA", "TIME WINDOW", "ESTIMASI KG"]
    for d, name in zip(days, sheet_names):
        dd = _date.fromisoformat(d)
        w = wb.create_sheet(name)
        w.cell(row=1, column=1, value=f"JADWAL PENJEMPUTAN {HARI_ID[dd.weekday()].upper()}, {dd:%d-%m-%Y}").font = Font(bold=True, size=13, color=GREEN)
        v = ev["per_day"].get(d)
        w.cell(row=2, column=1, value=(f"{v['n']} kunjungan · {v['trip']} trip · {num(v['km'], 1)} km · {num(v['kg'])} kg · {num(v['jam'], 1)} jam kerja armada" if v else "Tidak ada jadwal"))
        w.cell(row=2, column=8, value="← Ringkasan").hyperlink = "#'Ringkasan'!A1"
        _hdr(w, 4, det, [7, 8, 36, 12, 40, 18, 12, 14, 12])
        for (tgl, veh), sch in sorted(ev["sched"].items()):
            if tgl != d:
                continue
            w.append([])
            w.append([f"KENDARAAN {veh}", "", "", "", f"{len(sch['trips'])} trip · {len(sch['stops'])} kunjungan · {num(sch['km'], 1)} km"])
            for c in w[w.max_row]:
                c.font = Font(bold=True, color="FFFFFF")
                c.fill = PatternFill("solid", fgColor="15803D")
            for ti, tr in enumerate(sch["trips"], 1):
                w.append([f"Trip {ti}", "", f"Berangkat {hhmm(tr['berangkat'])} · kembali ke depot {hhmm(tr['kembali'])}",
                          "", f"{num(tr['km'], 1)} km · muatan {num(tr['kg'])} kg"])
                for c in w[w.max_row]:
                    c.font = bold
                    c.fill = sub_fill
                for x in sch["stops"]:
                    if x["trip"] != ti:
                        continue
                    b = bsu[x["node"]]
                    w.append([ti, x["urutan"], b["nama"], b["kode"], b["alamat"], b["kontak"], hhmm(x["tiba"]),
                              f'{b["jam_mulai"]}–{b["jam_selesai"]}', round(x["kg"], 1)])
    if unserved:
        w3 = wb.create_sheet("Tidak terlayani")
        _hdr(w3, 1, ["PERIODE", "NODE", "BSU/INSTANSI", "KG", "PRIORITAS"], [22, 8, 36, 10, 12])
        for u in unserved:
            w3.append([u["periode"], u["node_id"], bsu.get(u["node_id"], {}).get("nama"), round(u["kg"], 1),
                       "Wajib" if u["wajib"] else "Opsional"])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def rute_kendaraan_xlsx(ev, bsu):
    wb = Workbook()
    wb.remove(wb.active)
    by_veh = {}
    for (tgl, veh), s in ev["sched"].items():
        by_veh.setdefault(veh, []).append((tgl, s))
    for veh, items in sorted(by_veh.items()):
        ws = wb.create_sheet(veh.replace("/", "-")[:31])
        _hdr(ws, 1, ["TANGGAL", "TRIP", "URUTAN", "BSU/INSTANSI", "KODE", "LATITUDE", "LONGITUDE", "ESTIMASI TIBA",
                     "MUATAN (KG)", "MUATAN KUMULATIF (KG)"], [12, 7, 8, 36, 12, 11, 11, 12, 12, 14])
        for tgl, s in sorted(items):
            cum = {}
            for x in s["stops"]:
                cum[x["trip"]] = cum.get(x["trip"], 0) + x["kg"]
                b = bsu[x["node"]]
                ws.append([tgl, x["trip"], x["urutan"], b["nama"], b["kode"], b["lat"], b["lng"], hhmm(x["tiba"]),
                           round(x["kg"], 1), round(cum[x["trip"]], 1)])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def kpi_pdf(run, c, cards):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title="Laporan KPI Optimasi Rute")
    ss = getSampleStyleSheet()
    g = colors.HexColor("#166534")
    h = ss["Title"].clone("h", textColor=g, fontSize=16, alignment=0)
    body = ss["BodyText"].clone("b", fontSize=9.5, leading=13)
    el = [Paragraph("Laporan KPI Optimasi Rute – Bank Sampah Bersinar", h),
          Paragraph(f"Hasil optimasi #{run['id']}: {run['nama']}", body),
          Paragraph(f"Dibuat {datetime.now():%d-%m-%Y %H:%M}. Periode pembanding eksisting: "
                    f"{len(c['common'])} hari jadwal driver.", body), Spacer(1, 6 * mm)]
    data = [["KPI", "Eksisting", "Optimasi", "Perubahan"]] + [[k["label"], k["e"], k["o"], k["d"]] for k in cards]
    t = Table(data, colWidths=[62 * mm, 38 * mm, 38 * mm, 32 * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), g), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 9.5),
                           ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#DDE5DE")),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F6F2")]),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    el += [t, Spacer(1, 7 * mm), Paragraph("Jarak dan trip per hari", ss["Heading3"])]
    ev, evb = c["ev"], c["evb"]
    days = sorted(set(ev["per_day"]) | set(evb["per_day"] if evb else []))
    rows = [["Tanggal", "Jarak eksisting (km)", "Jarak optimasi (km)", "Trip eksisting", "Trip optimasi"]]
    for d in days:
        e = evb["per_day"].get(d) if evb else None
        o = ev["per_day"].get(d)
        rows.append([tgl_panjang(d), num(e["km"], 1) if e else "—", num(o["km"], 1) if o else "—",
                     num(e["trip"]) if e else "—", num(o["trip"]) if o else "—"])
    t2 = Table(rows, colWidths=[52 * mm, 32 * mm, 32 * mm, 27 * mm, 27 * mm], repeatRows=1)
    t2.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), g), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#DDE5DE")), ("ALIGN", (1, 1), (-1, -1), "RIGHT")]))
    el += [t2, Spacer(1, 6 * mm),
           Paragraph("Catatan metode: KPI eksisting dan optimasi dihitung dengan fungsi simulasi yang sama memakai matriks "
                     "jarak/waktu master. Urutan kunjungan eksisting mengikuti urutan baris jadwal driver; trip eksisting "
                     "dipotong saat muatan melewati kapasitas.", body)]
    doc.build(el)
    buf.seek(0)
    return buf
