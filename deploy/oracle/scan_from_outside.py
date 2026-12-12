#!/usr/bin/env python3
"""From OUTSIDE the VM (the Mac, a phone hotspot): is anything on the VM's public address answering?

  python3 deploy/oracle/scan_from_outside.py <vm-public-ip> [--ports 22,80,443,3000,3100,8000]

Tejmul's review, 2026-12-12: the security-list change must be "check[ed] afterwards with a scan from outside".
Run it from a network that is NOT allowed in: with Tailscale, any network (the public address is not the tailnet
one); with `lockdown-ssh.sh allow <ip>`, a different network from that ip, e.g. a phone hotspot.
Exit 0 = every port closed or filtered; exit 1 = something answered (named on stdout).
"""
from __future__ import annotations

import argparse
import socket
import sys

PORTS = (22, 80, 443, 3000, 3100, 8000)


def probe(host: str, port: int, timeout: float = 4.0) -> str:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return "OPEN"
    except ConnectionRefusedError:
        return "closed"      # something answered with a reset: the security list let it through to the VM
    except OSError:
        return "filtered"    # no answer: dropped by the security list or the VM's firewall


def scan(host: str, ports=PORTS, timeout: float = 4.0) -> dict[int, str]:
    return {p: probe(host, p, timeout) for p in ports}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("host")
    ap.add_argument("--ports", default=",".join(map(str, PORTS)))
    ap.add_argument("--timeout", type=float, default=4.0)
    a = ap.parse_args(argv)
    result = scan(a.host, [int(p) for p in a.ports.split(",")], a.timeout)
    for port, state in result.items():
        print(f"{port:>5}/tcp  {state}")
    opened = [p for p, s in result.items() if s == "OPEN"]
    if opened:
        print(f"NOT LOCKED DOWN: {', '.join(map(str, opened))} answered from outside")
        return 1
    if any(s == "closed" for s in result.values()):
        print("ok, but some ports were 'closed' rather than 'filtered': the security list still lets them reach the VM")
    else:
        print("ok: nothing answers from outside")
    return 0


if __name__ == "__main__":
    sys.exit(main())
