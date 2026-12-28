#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

for dependency in uv docker; do
  if ! command -v "$dependency" >/dev/null 2>&1; then
    echo "Missing dependency: $dependency" >&2
    exit 1
  fi
done

uv sync --locked
docker compose up -d --wait

demo_database="joblens_demo_$(date -u +%Y%m%d_%H%M%S)_$$"
demo_output="exports/$demo_database"
demo_url="postgresql://joblens:joblens_local@localhost:55432/$demo_database"

docker compose exec -T db createdb -U joblens "$demo_database"

echo "Demo database: $demo_database"
echo "Artifacts: $demo_output"
echo "Keep this database for inspection; each run creates a new database"

DATABASE_URL="$demo_url" uv run python scripts/verify_demo.py \
  --output-dir "$demo_output"
