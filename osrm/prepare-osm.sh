#!/usr/bin/env bash
# Tahap 1: unduh data OpenStreetMap Pulau Jawa (sekali) lalu potong ke Bandung Raya.
set -euo pipefail
OUT=/osrm/bandung.osm.pbf
if [ -s "$OUT" ] && [ "${OSM_REFRESH:-0}" != "1" ]; then
  echo "Data OSM Bandung sudah ada, dilewati. (Set OSM_REFRESH=1 untuk memperbarui.)"
  exit 0
fi
apt-get update -qq && apt-get install -y -qq --no-install-recommends ca-certificates curl osmium-tool >/dev/null
echo "Mengunduh ${OSM_URL} …"
curl -fL --retry 3 -o /osrm/source.osm.pbf "${OSM_URL}"
echo "Memotong wilayah ${BBOX} …"
osmium extract -b "${BBOX}" /osrm/source.osm.pbf -o "$OUT" --overwrite
rm -f /osrm/source.osm.pbf /osrm/bandung.osrm*
ls -lh "$OUT"
