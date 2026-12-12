#!/usr/bin/env bash
# Healthchecks ping for one systemd job (the unit's ExecStartPre / ExecStopPost):
#   hc-ping.sh <job> start | success | <any other systemd SERVICE_RESULT = fail>
# The URL is ZONULY_HC_<JOB> from /etc/zonuly/zonuly.env (tick.free -> ZONULY_HC_TICK_FREE), as in
# jobhunter/heartbeat.py. No URL = no ping. Never fails the job.
job="${1:?job}"; what="${2:-success}"
var="ZONULY_HC_$(printf '%s' "$job" | tr 'a-z.-' 'A-Z__')"
url="${!var:-}"
[ -n "$url" ] || exit 0
case "$what" in
  start) suffix="/start" ;;
  success) suffix="" ;;
  *) suffix="/fail" ;;
esac
curl -fsS -m 5 --retry 2 -o /dev/null "${url%/}${suffix}" || true
exit 0
