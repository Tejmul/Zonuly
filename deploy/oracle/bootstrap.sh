#!/usr/bin/env bash
# Set up a fresh Oracle Cloud Ubuntu 24.04 arm64 VM for ZoNuLy's 24/7 jobs. Idempotent: safe to run again.
#   curl -fsSL https://raw.githubusercontent.com/Tejmul/Zonuly/main/deploy/oracle/bootstrap.sh | sudo bash
#   (or: sudo bash deploy/oracle/bootstrap.sh from a checkout)
# It installs the tools, the `zonuly` account, the code in /opt/zonuly, the Python env (uv sync --frozen), the
# research tools the scrapers shell out to (Agent Reach, yt-dlp, mcporter → keyless Exa, gh), SSH hardening, firewall check,
# unattended upgrades and log rotation. It does NOT start any job and does NOT touch secrets: that is the cutover
# (deploy/oracle/README.md), so the Mac and this VM never run the schedule at the same time.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root (sudo)"; exit 1; }
cd /   # commands run as zonuly must not start in the caller's directory, which zonuly cannot read (CI rehearsal)

REPO_URL="${REPO_URL:-https://github.com/Tejmul/Zonuly.git}"
BRANCH="${BRANCH:-main}"
ZUSER=zonuly
ZHOME=/var/lib/zonuly
CODE=/opt/zonuly
AGENT_REACH_URL="${AGENT_REACH_URL:-https://github.com/Panniantong/Agent-Reach/archive/refs/heads/main.zip}"
MCPORTER_VERSION="${MCPORTER_VERSION:-0.13.13}"
export DEBIAN_FRONTEND=noninteractive
say() { printf '\n== %s\n' "$*"; }
# As the zonuly user with a clean, fixed environment — the same HOME and PATH its systemd units get. (CI rehearsal,
# 2026-12-12: with the caller's environment leaking through sudo, the uv installer wrote to the caller's ~/.config.)
as_z() { sudo -u "$ZUSER" env -i HOME="$ZHOME" USER="$ZUSER" LANG=C.UTF-8 \
           PATH="$ZHOME/.local/bin:/usr/local/bin:/usr/bin:/bin" "$@"; }

say "timezone Asia/Kolkata (the code reads the clock as IST; PLAN.md §2.5)"
timedatectl set-timezone Asia/Kolkata

say "packages"
apt-get update -q
apt-get install -y -q git sqlite3 zstd build-essential curl wget ca-certificates gnupg unzip \
  unattended-upgrades fail2ban logrotate rclone python3 jq
if ! command -v gh >/dev/null; then
  install -d -m 755 /etc/apt/keyrings
  wget -qO /etc/apt/keyrings/githubcli-archive-keyring.gpg https://cli.github.com/packages/githubcli-archive-keyring.gpg
  chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
    > /etc/apt/sources.list.d/github-cli.list
  apt-get update -q && apt-get install -y -q gh
fi
# mcporter 0.13.13 requires Node >= 24 (CI rehearsal 2026-12-12: Node 22 only warned at install, EBADENGINE)
# The apt Node in /usr/bin, by path: another node earlier on PATH (/usr/local/bin on CI runners) must not decide.
if ! [ -x /usr/bin/node ] || [ "$(/usr/bin/node -p 'process.versions.node.split(".")[0]')" -lt 24 ]; then
  curl -fsSL https://deb.nodesource.com/setup_24.x | bash -
  apt-get install -y -q nodejs
fi
[ -x /usr/bin/mcporter ] || PATH="/usr/bin:$PATH" /usr/bin/npm install -g --prefix /usr "mcporter@${MCPORTER_VERSION}"

say "account $ZUSER, $CODE, $ZHOME, /etc/zonuly"
id "$ZUSER" >/dev/null 2>&1 || useradd --system --home-dir "$ZHOME" --create-home --shell /usr/sbin/nologin "$ZUSER"
passwd -l "$ZUSER" >/dev/null                     # no password: reached only with sudo -u zonuly
install -d -o "$ZUSER" -g "$ZUSER" -m 755 "$CODE"
install -d -o "$ZUSER" -g "$ZUSER" -m 750 "$ZHOME"
install -d -o "$ZUSER" -g "$ZUSER" -m 700 /etc/zonuly

say "uv"
[ -x "$ZHOME/.local/bin/uv" ] || as_z sh -c 'curl -LsSf https://astral.sh/uv/install.sh | sh'
UV="$ZHOME/.local/bin/uv"

say "code ($BRANCH)"
if [ -d "$CODE/.git" ]; then
  as_z git -C "$CODE" fetch -q origin "$BRANCH"
  as_z git -C "$CODE" merge -q --ff-only "origin/$BRANCH" || echo "!! $CODE has local changes — not updated (use deploy.sh)"
else
  as_z git clone -q --branch "$BRANCH" "$REPO_URL" "$CODE"
fi
install -d -o "$ZUSER" -g "$ZUSER" "$CODE/logs" "$CODE/data"
# manual CLI runs see the same secrets. -L too: the link dangles until the secrets go in (§5), and -e follows it
[ -e "$CODE/.env" ] || [ -L "$CODE/.env" ] || ln -s /etc/zonuly/zonuly.env "$CODE/.env"

say "python env (uv sync --frozen)"
as_z env -C "$CODE" "$UV" sync --frozen

say "research tools: Agent Reach, yt-dlp, mcporter -> keyless Exa"
as_z "$UV" tool list 2>/dev/null | grep -q '^agent-reach ' || as_z "$UV" tool install "agent-reach @ $AGENT_REACH_URL"
as_z "$UV" tool list 2>/dev/null | grep -q '^yt-dlp ' || as_z "$UV" tool install 'yt-dlp[default]'
grep -qs '"exa"' "$ZHOME/.mcporter/mcporter.json" || as_z mcporter config add exa https://mcp.exa.ai/mcp --scope home

say "ssh: keys only"
# 01-: sshd keeps the first value it reads and Ubuntu's 50-cloud-init.conf may allow passwords (CI rehearsal 2026-12-12)
install -m 644 "$CODE/deploy/oracle/files/01-zonuly-ssh.conf" /etc/ssh/sshd_config.d/01-zonuly-ssh.conf
rm -f /etc/ssh/sshd_config.d/50-zonuly-ssh.conf                    # the old name, read too late to count
install -d -m 755 /run/sshd
sshd -t && { systemctl reload ssh 2>/dev/null || systemctl restart ssh; }
eff="$(sshd -T)"
for want in "passwordauthentication no" "kbdinteractiveauthentication no" "permitrootlogin no"; do
  grep -qx "$want" <<<"$eff" || { echo "!! sshd does not end up with '$want' — check /etc/ssh/sshd_config.d/"; exit 1; }
done
echo "sshd: keys only, no root login (checked with sshd -T)"

say "firewall: Oracle's own iptables rules (22/tcp + a final REJECT); no ufw — Oracle advises against it on its images"
if [ -f /etc/iptables/rules.v4 ]; then
  iptables -S INPUT | sed 's/^/  /'
  echo "  ingress stays 22/tcp only; lockdown-ssh.sh narrows that to Tailscale or one address (README §2a)"
else
  echo "  WARNING: /etc/iptables/rules.v4 is missing — not Oracle's Ubuntu image? lockdown-ssh.sh needs it"
fi
if command -v ufw >/dev/null && ufw status | grep -q 'Status: active'; then
  echo "  WARNING: ufw is active on top of Oracle's iptables rules; run 'ufw disable'"
fi

say "unattended security upgrades, fail2ban, log rotation"
install -m 644 "$CODE/deploy/oracle/files/20auto-upgrades" /etc/apt/apt.conf.d/20auto-upgrades
systemctl enable --now unattended-upgrades fail2ban >/dev/null
install -m 644 "$CODE/deploy/oracle/files/logrotate-zonuly" /etc/logrotate.d/zonuly

say "done — no job started. Next: deploy/oracle/README.md §4 (secrets), §5 (rehearsal), §6 (cutover)"
echo "python: $("$CODE/.venv/bin/python" --version)  uv: $("$UV" --version)  node: $(node --version)  gh: $(gh --version | head -1)"
echo "agent-reach: $(as_z "$ZHOME/.local/bin/agent-reach" version 2>/dev/null | head -c 120 || echo missing)"
