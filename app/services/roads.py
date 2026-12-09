"""Rute mengikuti jalan (OSRM) dan waktu tempuh berbasis lalu lintas (TomTom, opsional).

- OSRM: dicoba berurutan: (1) ROUTING_URL bila diisi, (2) layanan `osrm` di docker-compose, (3) server demo
  publik OSRM (router.project-osrm.org, butuh internet, untuk penelitian/demo). ROUTING_URL=off mematikan.
- TomTom: isi TOMTOM_API_KEY untuk (1) lapisan lalu lintas di peta dan (2) ETA berdasarkan pola lalu lintas
  hari & jam yang sama. Tanpa kunci, ETA memakai profil jam sibuk di pengaturan.
Semua hasil disimpan di tabel road_cache agar tidak memanggil layanan berulang kali.
"""
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

TIMEOUT_OSRM = 8
TIMEOUT_TOMTOM = 12
_status_cache = {"t": 0, "v": None}
_tile_cache = {}


PUBLIC_OSRM = "https://router.project-osrm.org"


def routing_candidates():
    env = (os.environ.get("ROUTING_URL") or "").strip()
    if env.lower() in ("off", "none", "0", "false"):
        return []
    out = [env.rstrip("/")] if env else []
    for u in ("http://osrm:5000", PUBLIC_OSRM):
        if u not in out:
            out.append(u)
    return out


def routing_url():
    """URL OSRM yang aktif (hasil cek terakhir), atau '' bila tidak ada yang terjangkau."""
    st = status()
    return st["osrm_url"] if st["osrm"] else ""


def tomtom_base():
    return os.environ.get("TOMTOM_BASE", "https://api.tomtom.com").rstrip("/")


def tomtom_key():
    return os.environ.get("TOMTOM_API_KEY", "").strip()


def _get_json(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": "bsb-route-optimizer/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _cache_get(con, key, max_age_days=None):
    r = con.execute("SELECT payload, created FROM road_cache WHERE key=?", (key,)).fetchone()
    if not r:
        return None
    if max_age_days is not None:
        if datetime.fromisoformat(r["created"]) < datetime.now() - timedelta(days=max_age_days):
            return None
    return json.loads(r["payload"])


def _cache_put(con, key, payload):
    con.execute("INSERT OR REPLACE INTO road_cache(key, payload, created) VALUES (?,?,?)",
                (key, json.dumps(payload), datetime.now().isoformat(timespec="seconds")))
    con.commit()


def status():
    """Cek ketersediaan layanan (disimpan 60 detik)."""
    ttl = 300 if (_status_cache["v"] or {}).get("osrm") else 30
    if time.time() - _status_cache["t"] < ttl and _status_cache["v"]:
        return _status_cache["v"]
    ok, msg, base, tried = False, "dimatikan (ROUTING_URL=off)", "", []
    for cand in routing_candidates():
        try:
            j = _get_json(f"{cand}/nearest/v1/driving/107.6322,-6.9818?number=1", 3 if cand == PUBLIC_OSRM else 2)
            if j.get("code") == "Ok":
                ok, base = True, cand
                msg = "aktif · server demo publik (butuh internet)" if cand == PUBLIC_OSRM else "aktif"
                break
            tried.append(f"{cand}: {j.get('message', 'tidak merespons')}")
        except Exception as e:  # noqa: BLE001
            tried.append(f"{cand.split('//')[-1]}: {type(e).__name__}")
    if not ok and tried:
        msg = "tidak terjangkau (" + "; ".join(tried) + ")"
    v = {"osrm": ok, "osrm_url": base, "osrm_msg": msg, "tomtom": bool(tomtom_key())}
    _status_cache.update(t=time.time(), v=v)
    return v


def osrm_route(con, pts):
    """pts: [(lat, lng), ...] berurutan. Kembalikan geometri jalan + jarak/waktu per ruas, atau None."""
    base = routing_url()
    if not base or len(pts) < 2:
        return None
    if base == PUBLIC_OSRM and len(pts) > 90:
        return None  # batas server demo publik
    key = "osrm:" + ";".join(f"{lat:.5f},{lng:.5f}" for lat, lng in pts)
    hit = _cache_get(con, key)
    if hit:
        return hit
    coords = ";".join(f"{lng:.6f},{lat:.6f}" for lat, lng in pts)
    try:
        j = _get_json(f"{base}/route/v1/driving/{coords}?overview=full&geometries=geojson", TIMEOUT_OSRM)
    except Exception:  # noqa: BLE001
        return None
    if j.get("code") != "Ok" or not j.get("routes"):
        return None
    r = j["routes"][0]
    out = {"coords": [[round(c[1], 6), round(c[0], 6)] for c in r["geometry"]["coordinates"]],
           "legs": [{"km": round(l["distance"] / 1000, 3), "min": round(l["duration"] / 60, 2)} for l in r["legs"]],
           "km": round(r["distance"] / 1000, 3), "min": round(r["duration"] / 60, 2)}
    _cache_put(con, key, out)
    return out


def next_same_weekday(d: date, minute: int):
    """TomTom hanya menerima waktu berangkat di masa depan: pakai hari yang sama minggu depan (pola tipikal)."""
    today = date.today()
    cand = today + timedelta(days=(d.weekday() - today.weekday()) % 7 or 7)
    return datetime(cand.year, cand.month, cand.day, minute // 60, minute % 60)


def tomtom_route(con, pts, day: date, depart_min: int):
    key_api = tomtom_key()
    if not key_api or len(pts) < 2 or len(pts) > 150:
        return None
    slot = int(depart_min // 15 * 15)
    key = f"tomtom:{day.weekday()}:{slot}:" + ";".join(f"{lat:.5f},{lng:.5f}" for lat, lng in pts)
    hit = _cache_get(con, key, max_age_days=7)
    if hit:
        return hit
    dep = next_same_weekday(day, slot)
    locs = ":".join(f"{lat:.6f},{lng:.6f}" for lat, lng in pts)
    q = urllib.parse.urlencode({"key": key_api, "traffic": "true", "travelMode": "car", "routeType": "fastest",
                                "departAt": dep.strftime("%Y-%m-%dT%H:%M:%S"), "computeTravelTimeFor": "all"})
    try:
        j = _get_json(f"{tomtom_base()}/routing/1/calculateRoute/{urllib.parse.quote(locs, safe=':,.-')}/json?{q}",
                      TIMEOUT_TOMTOM)
    except Exception:  # noqa: BLE001
        return None
    if not j.get("routes"):
        return None
    r = j["routes"][0]
    legs = []
    coords = []
    for l in r["legs"]:
        s = l["summary"]
        legs.append({"km": round(s["lengthInMeters"] / 1000, 3), "min": round(s["travelTimeInSeconds"] / 60, 2),
                     "delay": round(s.get("trafficDelayInSeconds", 0) / 60, 2),
                     "free": round(s.get("noTrafficTravelTimeInSeconds", s["travelTimeInSeconds"]) / 60, 2)})
        coords += [[round(p["latitude"], 6), round(p["longitude"], 6)] for p in l.get("points", [])]
    s = r["summary"]
    out = {"coords": coords, "legs": legs, "km": round(s["lengthInMeters"] / 1000, 3),
           "min": round(s["travelTimeInSeconds"] / 60, 2), "delay": round(s.get("trafficDelayInSeconds", 0) / 60, 2),
           "pola": dep.isoformat(timespec="minutes")}
    _cache_put(con, key, out)
    return out


def traffic_tile(z, x, y):
    """Proxy tile lalu lintas TomTom (kunci API tetap di server)."""
    key_api = tomtom_key()
    if not key_api:
        return None
    k = (z, x, y)
    hit = _tile_cache.get(k)
    if hit and time.time() - hit[0] < 120:
        return hit[1]
    url = f"{tomtom_base()}/traffic/map/4/tile/flow/relative0/{z}/{x}/{y}.png?key={key_api}&tileSize=256"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "bsb-route-optimizer/1.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            data = r.read()
    except Exception:  # noqa: BLE001
        return None
    if len(_tile_cache) > 2000:
        _tile_cache.clear()
    _tile_cache[k] = (time.time(), data)
    return data
