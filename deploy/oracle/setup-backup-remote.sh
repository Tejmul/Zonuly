#!/usr/bin/env bash
# One-time: the encrypted Google Drive remote for backups. Run on the VM as root, after
#   1. /etc/zonuly/backup-crypt.env holds ZONULY_BACKUP_CRYPT_PASSWORD and ZONULY_BACKUP_CRYPT_SALT (mode 600), and
#   2. the Drive token from `rclone authorize "drive" "" "drive.file"` on the Mac is saved in /etc/zonuly/drive-token.json.
# Writes zonuly's rclone.conf: `zdrive` (Drive, drive.file scope: rclone sees only the files it made) and
# `zdrive-crypt` (crypt over zdrive:zonuly-backups). Idempotent: re-running replaces both remotes.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
cd /   # zonuly cannot read the caller's directory
ZUSER="${ZUSER:-zonuly}"
set -a; . /etc/zonuly/backup-crypt.env; set +a
: "${ZONULY_BACKUP_CRYPT_PASSWORD:?}" "${ZONULY_BACKUP_CRYPT_SALT:?}"
token="$(tr -d '\n' < /etc/zonuly/drive-token.json)"
# as zonuly, with the clean HOME and PATH its systemd units get (bootstrap.sh, CI rehearsal 2026-12-12)
as_z() { sudo -u "$ZUSER" env -i HOME="/var/lib/zonuly" USER="$ZUSER" LANG=C.UTF-8 \
           PATH="/var/lib/zonuly/.local/bin:/usr/local/bin:/usr/bin:/bin" "$@"; }
as_z rclone config delete zdrive-crypt >/dev/null 2>&1 || true
as_z rclone config delete zdrive >/dev/null 2>&1 || true
as_z rclone config create zdrive drive scope=drive.file token="$token" config_is_local=false --non-interactive >/dev/null
as_z rclone config create zdrive-crypt crypt remote=zdrive:zonuly-backups \
  password="$ZONULY_BACKUP_CRYPT_PASSWORD" password2="$ZONULY_BACKUP_CRYPT_SALT" --obscure --non-interactive >/dev/null
chmod 600 "$(as_z rclone config file | tail -1)"
as_z rclone mkdir zdrive-crypt:zonuly
echo "remotes: $(as_z rclone listremotes | tr '\n' ' ')"
as_z rclone about zdrive: 2>/dev/null | sed -n '1,4p' || true
