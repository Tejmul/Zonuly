#!/usr/bin/env bash
# Take SSH off the public internet (2026-12-12, Tejmul: "does the runbook limit port 22 to your IP (or use Tailscale
# or a bastion)?"). Run as root on the VM, in this order:
#   lockdown-ssh.sh tailscale     join your tailnet (free Personal plan; prints a login URL the first time)
#   lockdown-ssh.sh close         ONLY from an SSH session that came in over Tailscale: SSH then answers on the
#                                 tailnet only; ufw drops port 22 everywhere else. Refuses otherwise, so it cannot
#                                 lock you out. Then remove 22 from the VCN security list in the console.
#   lockdown-ssh.sh allow <ip>    the alternative without Tailscale: port 22 only from one address (yours)
#   lockdown-ssh.sh open          undo (from the Oracle serial console, README §2a, if ever needed)
# Keys only, no root login (50-zonuly-ssh.conf) and fail2ban's sshd jail stay on in every mode.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root (sudo)"; exit 1; }
case "${1:-}" in
  tailscale)
    command -v tailscale >/dev/null || curl -fsSL https://tailscale.com/install.sh | sh
    tailscale up --ssh=false --hostname zonuly-vm
    echo "tailnet address: $(tailscale ip -4)"
    echo "Now, from the Mac (Tailscale app signed in to the same account): ssh -o HostName=$(tailscale ip -4) zonuly"
    ;;
  close)
    ts_ip="$(tailscale ip -4 2>/dev/null || true)"
    [ -n "$ts_ip" ] || { echo "Tailscale is not up — run: $0 tailscale"; exit 1; }
    client="${SSH_CONNECTION%% *}"
    case "$client" in
      100.*) ;;                                   # 100.64.0.0/10, the tailnet
      *) echo "this session came from $client, not over Tailscale — reconnect via $ts_ip first, then run close"; exit 1 ;;
    esac
    ufw allow in on tailscale0 to any port 22 proto tcp >/dev/null
    ufw delete allow OpenSSH >/dev/null 2>&1 || true
    ufw status verbose | sed -n '1,12p'
    echo "Done: SSH answers on $ts_ip (tailnet) only. Remove the 22/tcp ingress rule from the VCN security list."
    ;;
  allow)
    ip="${2:?the address to allow, e.g. 203.0.113.7}"
    client="${SSH_CONNECTION%% *}"
    [ "$client" = "$ip" ] || { echo "this session comes from $client, not $ip — allowing $ip would cut you off"; exit 1; }
    ufw allow from "$ip" to any port 22 proto tcp >/dev/null
    ufw delete allow OpenSSH >/dev/null 2>&1 || true
    ufw status verbose | sed -n '1,12p'
    echo "Done: SSH from $ip only. Set the VCN security list's 22/tcp source to $ip/32 too. If your ISP changes"
    echo "your address you will need the serial console (README §2a) — Tailscale avoids that."
    ;;
  open)
    ufw allow OpenSSH >/dev/null && ufw status | sed -n '1,8p'
    ;;
  *) sed -n '2,13p' "$0"; exit 1 ;;
esac
