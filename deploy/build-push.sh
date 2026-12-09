#!/usr/bin/env bash
# Build dan push image ke registry (Linux/macOS/WSL).
# Contoh: ./deploy/build-push.sh registry.domainanda.com 1.0.0
set -euo pipefail
REGISTRY="${1:?registry, mis. registry.domainanda.com atau docker.io/namaakun}"
TAG="${2:-$(date +%Y.%m.%d-%H%M)}"
IMG="$REGISTRY/bsb-route-optimizer"
cd "$(dirname "$0")/.."
docker build --platform linux/amd64 -t "$IMG:$TAG" -t "$IMG:latest" .
docker push "$IMG:$TAG"
docker push "$IMG:latest"
echo "Selesai. Pakai IMAGE=$IMG:$TAG di stack Portainer."
