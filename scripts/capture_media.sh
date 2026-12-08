#!/bin/sh
# Re-create docs/media/*.png and demo.gif from a fresh demo stack.
# WARNING: `docker compose down -v` deletes the local demo data (documents, exports, ledger) first.
# Chromium runs only inside the `capture` container and may only reach the demo services.
set -eu
cd "$(dirname "$0")/.."
OUT=docs/media
mkdir -p "$OUT"
run_capture() {
  docker compose --profile media run --rm --no-deps --user "$(id -u):$(id -g)" -e HOME=/tmp \
    capture python capture.py "$1" /out
}
docker compose --profile media build capture
docker compose down -v
docker compose up -d --build --wait
docker compose run --rm cli seed
for _ in $(seq 1 90); do
  left=$(docker compose exec -T db psql -U postgres -d idp -tAc \
    "SELECT count(*) FROM idp.documents WHERE status IN ('queued', 'processing')")
  [ "$left" -eq 0 ] && break
  sleep 2
done
sleep 4  # exports of the auto-approved documents
run_capture cover
run_capture shots   # before the GIF: the GIF approves one document
run_capture gif
ls -l "$OUT"
