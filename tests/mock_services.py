"""Server tiruan OSRM + TomTom untuk uji lokal tanpa internet (format respons mengikuti API aslinya).

    python tests/mock_services.py 5055
    ROUTING_URL=http://127.0.0.1:5055 TOMTOM_API_KEY=x TOMTOM_BASE=http://127.0.0.1:5055 flask --app wsgi run
Geometri tiruan berbentuk 'tangga' (bukan jalan sungguhan) hanya untuk menguji alur aplikasi.
"""
import json
import math
import re
import struct
import sys
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def km(a, b):
    return math.hypot((a[0] - b[0]) * 110.6, (a[1] - b[1]) * 110.3) * 1.3


def leg_path(a, b):
    """a,b = (lng, lat); jalur zig-zag 4 segmen."""
    mx = a[0] + (b[0] - a[0]) * 0.5
    return [a, (mx, a[1]), (mx, (a[1] + b[1]) / 2 + 0.002), (mx, b[1]), b]


def png(color):
    raw = b"".join(b"\x00" + bytes(color) * 256 for _ in range(256))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 256, 256, 8, 6, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


TILE = png((220, 38, 38, 40))


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, obj, ctype="application/json"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = self.path
        if p.startswith("/nearest/"):
            return self.send({"code": "Ok", "waypoints": [{"location": [107.6322, -6.9818]}]})
        m = re.match(r"/route/v1/driving/([^?]+)", p)
        if m:
            pts = [tuple(map(float, c.split(","))) for c in m.group(1).split(";")]
            coords, legs = [], []
            for a, b in zip(pts, pts[1:]):
                seg = leg_path(a, b)
                coords += seg if not coords else seg[1:]
                d = km((a[1], a[0]), (b[1], b[0]))
                legs.append({"distance": d * 1000, "duration": d / 22 * 3600})
            return self.send({"code": "Ok", "routes": [{"geometry": {"type": "LineString", "coordinates": coords},
                              "legs": legs, "distance": sum(l["distance"] for l in legs),
                              "duration": sum(l["duration"] for l in legs)}]})
        m = re.match(r"/routing/1/calculateRoute/([^/]+)/json", p)
        if m:
            from urllib.parse import unquote
            pts = [tuple(map(float, c.split(","))) for c in unquote(m.group(1)).split(":")]
            legs = []
            for a, b in zip(pts, pts[1:]):
                d = km(a, b)
                free = d / 25 * 3600
                legs.append({"summary": {"lengthInMeters": d * 1000, "travelTimeInSeconds": free * 1.3,
                                         "trafficDelayInSeconds": free * 0.3, "noTrafficTravelTimeInSeconds": free},
                             "points": [{"latitude": y, "longitude": x} for x, y in leg_path((a[1], a[0]), (b[1], b[0]))]})
            s = {k: sum(l["summary"][k] for l in legs) for k in legs[0]["summary"]}
            return self.send({"routes": [{"summary": s, "legs": legs}]})
        if p.startswith("/traffic/map/"):
            return self.send(TILE, "image/png")
        self.send_response(404)
        self.end_headers()


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 5055), H).serve_forever()
