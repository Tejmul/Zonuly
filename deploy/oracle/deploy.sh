#!/usr/bin/env bash
# Ship an update to the VM: sudo /opt/zonuly/deploy/oracle/deploy.sh
# Fast-forwards /opt/zonuly to origin/main, syncs the Python env, regenerates the systemd units from config.yaml
# (so a timetable change in config lands too), and restarts the two long-running services. A oneshot job that is
# running keeps its old code until it ends; the next run uses the new code.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root (sudo)"; exit 1; }
cd /   # zonuly cannot read the caller's directory
ZUSER=zonuly; CODE=/opt/zonuly; UV=/var/lib/zonuly/.local/bin/uv
BRANCH="${BRANCH:-main}"
# as zonuly, with the clean HOME and PATH its systemd units get (bootstrap.sh, CI rehearsal 2026-12-12)
as_z() { sudo -u "$ZUSER" env -i HOME="/var/lib/zonuly" USER="$ZUSER" LANG=C.UTF-8 \
           PATH="/var/lib/zonuly/.local/bin:/usr/local/bin:/usr/bin:/bin" "$@"; }
# files the jobs rewrite themselves (the tick's kg step, the plan notice) — reset before the pull;
# any other local change stops the deploy rather than being thrown away
GENERATED="knowledge/BRIEF.md data/plan-notice.txt"
for f in $(as_z git -C "$CODE" status --porcelain --untracked-files=no | awk '{print $2}'); do
  case " $GENERATED " in
    *" $f "*) as_z git -C "$CODE" checkout -- "$f" ;;
    *) echo "deploy: $f has local changes on the VM — not deploying"; exit 1 ;;
  esac
done
before="$(as_z git -C "$CODE" rev-parse --short HEAD)"
as_z git -C "$CODE" fetch -q origin "$BRANCH"
as_z git -C "$CODE" merge -q --ff-only "origin/$BRANCH"
after="$(as_z git -C "$CODE" rev-parse --short HEAD)"
as_z env -C "$CODE" "$UV" sync --frozen
"$CODE/.venv/bin/python" "$CODE/scripts/run.py" schedule install --systemd --all >/dev/null
chown -R "$ZUSER:$ZUSER" "$CODE"
systemctl restart zonuly-api.service zonuly-social-bluesky.service 2>/dev/null || true
echo "deployed $before -> $after"
systemctl list-timers 'zonuly-*' --no-pager | tail -n +1 | head -30
