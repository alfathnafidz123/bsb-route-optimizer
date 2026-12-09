#!/bin/sh
# Tahap 2: proses data OSM menjadi graf jalan OSRM (profil mobil, algoritma MLD).
set -eu
if [ -s /osrm/bandung.osrm.mldgr ]; then
  echo "Graf OSRM sudah ada, dilewati."
  exit 0
fi
osrm-extract -p /opt/car.lua /osrm/bandung.osm.pbf
osrm-partition /osrm/bandung.osrm
osrm-customize /osrm/bandung.osrm
echo "Graf OSRM siap."
