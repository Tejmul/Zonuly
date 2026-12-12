#!/usr/bin/env bash
# Build the VM's env file from the Mac's .env by ALLOWLIST (Tejmul, 2026-12-12: no X cookies, no Apify, no scrape.do;
# Zoho is unused there). Prints names only, never values.
#   deploy/oracle/make-vm-env.sh [.env] > /tmp/zonuly.env   # then scp it to the VM's /etc/zonuly/zonuly.env (mode 600)
# Pass WITH_GMAIL=1 to include GMAIL_APP_PASSWORD (only the tick's reply check reads it; see README §4).
set -euo pipefail
src="${1:-.env}"
allow=(OPENROUTER_API_KEY EXA_API_KEY GITHUB_TOKEN INDEXNOW_KEY)
[ "${WITH_GMAIL:-0}" = 1 ] && allow+=(GMAIL_APP_PASSWORD)
echo "# /etc/zonuly/zonuly.env — made by deploy/oracle/make-vm-env.sh on $(date +%F); mode 600, owner zonuly"
echo "ZONULY_DB_PATH=/var/lib/zonuly/jobhunter.db"
echo "ZONULY_SENDING_DISABLED=1   # no mail leaves the VM, whatever config says"
for k in "${allow[@]}"; do
  line="$(grep -E "^${k}=" "$src" | tail -1 || true)"
  if [ -n "$line" ]; then echo "$line"; echo "included $k" >&2; else echo "missing  $k" >&2; fi
done
echo "# Healthchecks (README §4): ZONULY_HC_TICK_FREE= ZONULY_HC_AUDIT= ZONULY_HC_BACKUP= ZONULY_HC_BACKUP_VERIFY= ZONULY_HC_POLL_HOT="
left_out="$(grep -oE '^[A-Za-z_][A-Za-z0-9_]*=' "$src" | tr -d = | grep -vxF -f <(printf '%s\n' "${allow[@]}") | tr '\n' ' ')"
echo "left out: $left_out" >&2
