"""The VM's /etc/zonuly/zonuly.env, read the way systemd reads it.

Tejmul's review, 2026-12-12: "systemd doesn't strip a # comment at the end of a line in that file. If so, the
value becomes the whole line … Worse, values from that file override the units' own
Environment=ZONULY_SENDING_DISABLED=1". And: "The VM would get the Mac's GitHub token, not the new limited one …
It should read the new token from its own file and fail if that file is missing."
"""
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from jobhunter.outreach import gmail

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "deploy" / "oracle" / "make-vm-env.sh"
MAC_TOKEN = "github_pat_MACTOKENxxxxxxxxxxxx"
VM_TOKEN = "github_pat_VMREADxxxxxxxxxxxxxx"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def systemd_env(text: str) -> dict:
    """EnvironmentFile= rules (systemd.exec(5)): a line is a comment only when it STARTS with # or ;.
    A '#' later in the line is part of the value. Whole-value quotes are removed."""
    env = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        env[key.strip()] = value
    return env


def test_the_parser_keeps_a_trailing_comment_like_systemd():
    assert systemd_env("A=1 # note\n# B=2\n;C=3\nD='x y'\n") == {"A": "1 # note", "D": "x y"}


def _run(tmp_path, *, github="ok", token=VM_TOKEN, token_file=True, extra=()):
    fake = tmp_path / "bin"
    fake.mkdir(exist_ok=True)
    curl = fake / "curl"
    # A stand-in for GitHub's status codes. FAKE_GITHUB: ok = a valid token granted no repo; granted = granted the
    # repos (collaborators 200); fail = a bad token / no network (401 everywhere).
    curl.write_text('#!/bin/sh\nfor a; do url="$a"; done\n'
                    'case "$FAKE_GITHUB:$url" in fail:*) printf 401 ;; *:*/user) printf 200 ;;\n'
                    '  granted:*/collaborators) printf 200 ;; *) printf 403 ;; esac\n')
    curl.chmod(curl.stat().st_mode | stat.S_IXUSR)
    mac_env = tmp_path / "mac.env"
    mac_env.write_text(f"GITHUB_TOKEN={MAC_TOKEN}\nOPENROUTER_API_KEY=sk-or-abc # trailing note\n"
                       "EXA_API_KEY=exa123\nAPIFY_TOKEN=apify-secret\nX_AUTH_TOKEN=xcookie\n"
                       "ZONULY_SENDING_DISABLED=0\n")
    args = ["bash", str(SCRIPT), "--env", str(mac_env)]
    if token_file:
        tf = tmp_path / "vm-read-token.txt"
        tf.write_text(token + "\n")
        args += ["--github-read-token", str(tf)]
    env = {"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(tmp_path), "FAKE_GITHUB": github}
    return subprocess.run([*args, *extra], capture_output=True, text=True, env=env, cwd=tmp_path)


def test_the_sending_switch_reaches_systemd_as_exactly_1(tmp_path):
    r = _run(tmp_path)
    assert r.returncode == 0, r.stderr
    env = systemd_env(r.stdout)
    assert env["ZONULY_SENDING_DISABLED"] == "1"
    assert env["ZONULY_DB_PATH"] == "/var/lib/zonuly/jobhunter.db"
    # No line carries a value and then a comment — systemd would keep the comment.
    assert all(" #" not in v for v in env.values())
    assert env["OPENROUTER_API_KEY"] == "sk-or-abc"
    # The Mac's own ZONULY_SENDING_DISABLED=0 is not on the allowlist, so it cannot turn the switch off.
    assert r.stdout.count("ZONULY_SENDING_DISABLED=") == 1


def test_the_vm_gets_its_own_read_token_never_the_macs(tmp_path):
    r = _run(tmp_path)
    assert r.returncode == 0, r.stderr
    env = systemd_env(r.stdout)
    assert env["GITHUB_TOKEN"] == VM_TOKEN
    assert MAC_TOKEN not in r.stdout
    for left_out in ("APIFY_TOKEN", "X_AUTH_TOKEN"):
        assert left_out not in env
    # Names only on stderr, never a value.
    assert VM_TOKEN not in r.stderr and "sk-or-abc" not in r.stderr


def test_no_token_file_no_env_file(tmp_path):
    r = _run(tmp_path, token_file=False)
    assert r.returncode != 0 and r.stdout == ""
    assert "--github-read-token" in r.stderr


def test_an_empty_token_file_is_refused(tmp_path):
    r = _run(tmp_path, token="")
    assert r.returncode != 0 and "GITHUB_TOKEN" not in r.stdout


@pytest.mark.parametrize("github", ["granted", "fail"])
def test_a_token_granted_a_repo_or_unconfirmed_is_refused(tmp_path, github):
    """Owner-role push flags prove nothing for a fine-grained token; being granted the repo at all is refused."""
    r = _run(tmp_path, github=github)
    assert r.returncode != 0
    assert VM_TOKEN not in r.stdout


@pytest.mark.parametrize("value,disabled", [
    ("1", True), ("1 # no mail leaves the VM", True), ("yes", True), ("garbage", True),
    ("", False), ("0", False), ("false", False), ("off", False), ("no", False),
])
def test_the_switch_fails_closed(monkeypatch, value, disabled):
    """Anything but an explicit 'off' keeps sending off: a mangled value must never turn the switch off."""
    monkeypatch.setenv(gmail.SENDING_DISABLED_ENV, value)
    assert gmail.sending_disabled() is disabled


@pytest.mark.parametrize("value,starts", [("1", True), ("1 # no mail leaves the VM", False), ("0", False), (None, False)])
def test_every_unit_refuses_to_start_unless_the_switch_is_exactly_1(value, starts):
    """The units' ExecStartPre guard, run the way systemd runs it ($$ becomes $, then /bin/sh -c)."""
    import shlex
    from jobhunter import schedule
    argv = shlex.split(schedule.SENDING_GUARD.removeprefix("ExecStartPre=").replace("$$", "$"))
    env = {"PATH": "/usr/bin:/bin"} | ({} if value is None else {"ZONULY_SENDING_DISABLED": value})
    assert (subprocess.run(argv, env=env, capture_output=True).returncode == 0) is starts
