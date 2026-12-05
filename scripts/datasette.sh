#!/usr/bin/env bash
# A read-only browser over jobhunter.db for debugging (2026-12-06, upgrade brief WP2): "show me every
# job from source X today", scrape_run by source, without building another page.
#
# LOCALHOST ONLY. The database holds people's names and addresses: this binds to 127.0.0.1 and must
# never be exposed (no --host 0.0.0.0, no tunnel). Datasette 0.65 opens the file read-only and runs
# no writes without plugins; none are installed here.
#
# Not a project dependency: uvx fetches the pinned release (Apache-2.0, ~60 MB RAM) into its own cache
# on first use, so nothing is added to pyproject.toml or the public API build.
#
#   scripts/datasette.sh            # http://127.0.0.1:8001
#   PORT=8010 scripts/datasette.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DB="${ZONULY_DB_PATH:-$ROOT/jobhunter.db}"
exec uvx --from "datasette==0.65.6" datasette serve "$DB" \
  --host 127.0.0.1 --port "${PORT:-8001}" \
  --setting sql_time_limit_ms 5000 \
  --setting max_returned_rows 2000
