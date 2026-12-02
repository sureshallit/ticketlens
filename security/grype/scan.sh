#!/usr/bin/env bash
# Scans a local Docker image with Grype, using Grype's own container (nothing to install).
# Writes grype-<tag>.txt and grype-<tag>.json next to this script.
set -euo pipefail
IMAGE="${1:-ticketlens-api:local}"
TAG="${IMAGE##*:}"
OUT="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

docker save "$IMAGE" -o "$WORK/image.tar"          # scan an archive: no Docker socket inside the container
export MSYS_NO_PATHCONV=1                          # Git Bash on Windows: keep /scan as a container path
docker run --rm -v "$WORK:/scan" -v grype-db:/root/.cache/grype anchore/grype:latest \
  docker-archive:/scan/image.tar -o table=/scan/grype.txt -o json=/scan/grype.json
cp "$WORK/grype.txt" "$OUT/grype-$TAG.txt"
cp "$WORK/grype.json" "$OUT/grype-$TAG.json"
echo "Wrote $OUT/grype-$TAG.txt and $OUT/grype-$TAG.json"
