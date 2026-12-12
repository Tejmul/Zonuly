#!/usr/bin/env bash
# Restore a backup from the encrypted Drive remote to a NEW file and prove it is whole:
#   restore.sh latest|<jobhunter-daily-YYYYMMDD-HHMM.db.zst> <dest.db>
# Never overwrites: to put it live, stop the jobs (run.py schedule uninstall --all), move the file into place
# (ZONULY_DB_PATH), check it, then install again. Also runs on the Mac (brew install rclone zstd) with the same
# rclone config — that is the way back if the VM is gone.
set -euo pipefail
REMOTE="${ZONULY_BACKUP_REMOTE:-zdrive-crypt:zonuly}"
which="${1:?latest or a file name}"; dest="${2:?destination .db path}"
[ ! -e "$dest" ] || { echo "restore.sh: $dest exists — choose a new path"; exit 1; }
if [ "$which" = latest ]; then
  which="$(rclone lsf "$REMOTE" --files-only --include 'jobhunter-daily-*.db.zst' | sort | tail -1)"
  [ -n "$which" ] || { echo "restore.sh: no backups on $REMOTE"; exit 1; }
fi
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
rclone copyto "$REMOTE/$which" "$tmp/$which"
zstd -d -q -o "$dest" "$tmp/$which"
check="$(sqlite3 "$dest" 'PRAGMA integrity_check;')"
[ "$check" = ok ] || { echo "restore.sh: integrity_check says: $check"; exit 1; }
echo "restore.sh: $which -> $dest ($(du -h "$dest" | cut -f1)), integrity ok"
for t in company job contact scrape_run; do
  printf '  %-12s %s rows\n' "$t" "$(sqlite3 "$dest" "SELECT count(*) FROM $t;" 2>/dev/null || echo '?')"
done
