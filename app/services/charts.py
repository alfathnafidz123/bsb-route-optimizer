"""Geometri grafik SVG (dihitung di server agar tampilan sama dengan rancangan)."""
import math

ROUTE_COLORS = ["#15803D", "#2563EB", "#EA580C", "#7C3AED", "#0891B2", "#DB2777", "#CA8A04", "#0F766E"]


def nice_max(v, steps=4):
    if v <= 0:
        return 1, [0, 1]
    raw = v / steps
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            step = m * mag
            break
    top = step * math.ceil(v / step)
    ticks = [round(step * i, 6) for i in range(int(round(top / step)) + 1)]
    return top, ticks


def grouped_bars(labels, a, b, width=1000, height=280, base=250, plot_h=200, x0=50):
    """Dua seri (eksisting = a, optimasi = b) per kategori."""
    vmax, ticks = nice_max(max([0] + list(a) + list(b)))
    n = max(1, len(labels))
    gw = (width - x0 - 10) / n
    bw = max(4, min(14, gw / 2 - 2))
    bars, labs = [], []
    for i, lab in enumerate(labels):
        cx = x0 + i * gw + gw / 2
        ha = (a[i] or 0) / vmax * plot_h
        hb = (b[i] or 0) / vmax * plot_h
        bars.append(dict(xa=round(cx - bw - 1, 1), ya=round(base - ha, 1), ha=round(ha, 1),
                         xb=round(cx + 1, 1), yb=round(base - hb, 1), hb=round(hb, 1), w=round(bw, 1)))
        labs.append(dict(x=round(cx, 1), l=lab))
    tk = [dict(y=round(base - t / vmax * plot_h, 1), l=t) for t in ticks]
    return dict(bars=bars, labs=labs, ticks=tk, w=width, h=height, x0=x0, x1=width - 10, base=base)


def histogram(values, bin_size=4, width=540, base=200, plot_h=170, x0=50):
    if not values:
        return dict(bars=[], w=width)
    top = int(math.ceil(max(values) / bin_size)) * bin_size
    bins = list(range(0, top + bin_size, bin_size))[:-1] or [0]
    counts = [sum(1 for v in values if lo <= v < lo + bin_size) for lo in bins]
    counts[-1] += sum(1 for v in values if v >= bins[-1] + bin_size)
    cmax = max(counts) or 1
    slot = (width - x0 - 10) / len(bins)
    bw = slot * 0.8
    bars = []
    for i, (lo, c) in enumerate(zip(bins, counts)):
        h = c / cmax * plot_h
        x = x0 + i * slot
        bars.append(dict(x=round(x, 1), y=round(base - h, 1), h=round(h, 1), w=round(bw, 1), n=c,
                         tx=round(x + bw / 2, 1), ty=round(base - h - 6, 1), l=f"{lo}–{lo + bin_size}"))
    return dict(bars=bars, w=width, base=base, x0=x0 - 10)


def gantt(rows, t_start, t_end, width=1000, label_w=170):
    """rows: [{label, trips:[{berangkat, kembali, color, text}]}]."""
    t_end = max(t_end, max([t["kembali"] for r in rows for t in r["trips"]] + [t_end]))
    t_end = int(math.ceil(t_end / 60) * 60)
    span = max(60, t_end - t_start)
    plot_w = width - label_w - 30

    def X(t):
        return round(label_w + (t - t_start) / span * plot_w, 1)
    ticks = [dict(x=X(t), l=f"{t // 60:02d}:00") for t in range(t_start - t_start % 60, t_end + 1, 60) if t >= t_start]
    out = []
    for i, r in enumerate(rows):
        y = 50 + i * 56
        bars = []
        for t in r["trips"]:
            bars.append(dict(x=X(t["berangkat"]), w=max(2, round(X(t["kembali"]) - X(t["berangkat"]), 1)), y=y,
                             c=t["color"], t=t["text"], tx=round(X(t["berangkat"]) + 8, 1), ty=y + 23,
                             ux=X(t["kembali"]), uw=round(X(t["kembali"] + t.get("bongkar", 30)) - X(t["kembali"]), 1)))
        out.append(dict(y=y + 22, label=r["label"], bars=bars))
    h = 50 + len(rows) * 56 + 10
    return dict(rows=out, ticks=ticks, h=h, w=width)
