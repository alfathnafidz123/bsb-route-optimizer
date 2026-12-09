"""Bangun data batas wilayah Bandung Raya dari GeoJSON desa (HDX/BPS 2020, CC BY-IGO).

Sumber: https://data.humdata.org/dataset/cod-ab-idn (dipecah per kabupaten oleh github.com/JfrAziz/indonesia-district).
Keluaran:
  app/static/data/wilayah.geojson   -> 4 poligon kab/kota (disederhanakan) untuk tampilan peta
  app/data/kecamatan.json           -> poligon kecamatan (disederhanakan) untuk menentukan wilayah tiap BSU
Pemakaian: python tools/build_wilayah.py <folder id32_jawa_barat>
Hanya diperlukan sekali (butuh shapely); aplikasi sendiri tidak memerlukan shapely.
"""
import json, os, sys
from collections import defaultdict
from shapely.geometry import shape, mapping
from shapely.ops import unary_union

SRC = {
    "Kota Bandung": "id3273_kota_bandung/id3273_kota_bandung.geojson",
    "Kab. Bandung": "id3204_bandung/id3204_bandung.geojson",
    "Kab. Bandung Barat": "id3217_bandung_barat/id3217_bandung_barat.geojson",
    "Kota Cimahi": "id3277_kota_cimahi/id3277_kota_cimahi.geojson",
}
root = sys.argv[1]
here = os.path.dirname(os.path.abspath(__file__))
out_static = os.path.join(here, "..", "app", "static", "data", "wilayah.geojson")
out_kec = os.path.join(here, "..", "app", "data", "kecamatan.json")


def rings(geom):
    polys = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
    return [[[round(x, 5), round(y, 5)] for x, y in p.exterior.coords] for p in polys if not p.is_empty]


feats, kec_out = [], []
for wil, rel in SRC.items():
    fc = json.load(open(os.path.join(root, rel)))
    by_kec = defaultdict(list)
    for f in fc["features"]:
        by_kec[f["properties"]["district"]].append(shape(f["geometry"]).buffer(0))
    kec_geoms = {}
    for kec, gs in by_kec.items():
        g = unary_union(gs).buffer(0.00005).buffer(-0.00005)
        kec_geoms[kec] = g
        kec_out.append({"wil": wil, "kec": kec, "rings": rings(g.simplify(0.0002, preserve_topology=True))})
    whole = unary_union(list(kec_geoms.values())).buffer(0.0002).buffer(-0.0002)
    simp = whole.simplify(0.0006, preserve_topology=True)
    c = whole.representative_point()
    feats.append({"type": "Feature", "properties": {"wilayah": wil, "label_lat": round(c.y, 5), "label_lng": round(c.x, 5),
                                                     "kecamatan": len(kec_geoms)},
                  "geometry": json.loads(json.dumps(mapping(simp), default=float))})
    print(wil, len(kec_geoms), "kecamatan")


def rnd(o):
    if isinstance(o, float):
        return round(o, 5)
    if isinstance(o, (list, tuple)):
        return [rnd(x) for x in o]
    if isinstance(o, dict):
        return {k: rnd(v) for k, v in o.items()}
    return o


json.dump({"type": "FeatureCollection", "attribution": "Batas wilayah: BPS 2020 via HDX (CC BY-IGO)",
           "features": rnd(feats)}, open(out_static, "w"), separators=(",", ":"))
json.dump({"sumber": "BPS 2020 via HDX (CC BY-IGO)", "kecamatan": kec_out}, open(out_kec, "w"), separators=(",", ":"))
print(os.path.getsize(out_static), os.path.getsize(out_kec))
