"""Code-like addresses are snapshot stand-ins, never stored, and are masked (review issue 8, 2026-12-05).

The review saw ade34bc9@latch.bio, h81d859e@sarvam.ai and k3be2d47@latch.bio on the public site.
They are scripts/make_demo_db._stand_in(): the public snapshot replaces every address with the
first letter + 7 hex of its hash. None is in the live database. On a public instance an address is
now shown as "a•••@latch.bio" to everyone, the signed-in operator included.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

from jobhunter import access

ROOT = Path(__file__).resolve().parent.parent


def _demo():
    spec = importlib.util.spec_from_file_location("make_demo_db", ROOT / "scripts" / "make_demo_db.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["make_demo_db"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_the_stand_in_has_the_shape_the_review_saw():
    mod = _demo()
    out = mod._ADDRESS.sub(mod._stand_in, "write to asha.rao@latch.bio today")
    addr = out.split()[2]
    assert re.fullmatch(r"a[0-9a-f]{7}@latch\.bio", addr)
    assert mod._ADDRESS.sub(mod._stand_in, "asha.rao@latch.bio") == addr   # deterministic


def test_locally_nothing_is_masked(monkeypatch):
    monkeypatch.setattr(access, "PUBLIC", False)
    assert access.redact_contact({"email": "asha@latch.bio"})["email"] == "asha@latch.bio"


def test_on_a_public_instance_the_operator_sees_a_mask_too(monkeypatch):
    monkeypatch.setattr(access, "PUBLIC", True)
    tok = access.set_operator(True)
    try:
        row = access.redact_contact({"email": "ade34bc9@latch.bio", "mailed_by_tejmul": True})
        assert row["email"] == "a•••@latch.bio"
        assert row["mailed_by_tejmul"] is True          # the operator still sees his own record
        assert access.redact_email({"to_email": "h81d859e@sarvam.ai"})["to_email"] == "h•••@sarvam.ai"
    finally:
        access.reset_operator(tok)


def test_on_a_public_instance_a_visitor_sees_a_mask(monkeypatch):
    monkeypatch.setattr(access, "PUBLIC", True)
    row = access.redact_contact({"email": "k3be2d47@latch.bio", "mailed_by_tejmul": True})
    assert row["email"] == "k•••@latch.bio" and row["mailed_by_tejmul"] is False
