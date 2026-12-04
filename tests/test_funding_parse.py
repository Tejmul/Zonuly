"""Funding text into structured fields (review issue 6, 2026-12-05).

latch.bio's header said "RAISED —" while its stored text read "Total Funding: USD 163,200,000 -
Series b (2026-04-01): USD 130.". Every case below is a real stored line.
"""

from __future__ import annotations

import importlib.util
import sqlite3
import sys
from pathlib import Path

import pytest

from jobhunter import guardrails

ROOT = Path(__file__).resolve().parent.parent


def test_latch_bio_total_stage_and_date_but_never_a_truncated_round():
    f = guardrails.parse_funding_text(
        "- Annual Revenue: USD 1,000,000 - Total Funding: USD 163,200,000 - Series b (2026-04-01): USD 130.")
    assert f == {"amount_usd_m": None, "total_usd_m": 163.2, "announced": "2026-04-01", "stage": "Series B"}


def test_a_full_directory_line():
    f = guardrails.parse_funding_text("- Total Funding: USD 35,591,849 - Series a (2024-11-20): USD 11,000,000")
    assert f["amount_usd_m"] == 11.0 and f["total_usd_m"] == 35.59 and f["stage"] == "Series A"


@pytest.mark.parametrize("text,amount", [
    ("Flam Bags $40 Mn To Offer Immersive Content To Enterprises", 40.0),
    ("Bengaluru firm Pixxel raises $100 million to build infrastructure", 100.0),
    ("Intergrid secures €23.5M to power autonomous industrial energy operations", 25.38),
    ("Zepto raises Rs 400 crore from Motilal", 45.455),
    ("Magic Vision lands €600K for AI-powered monitoring", 0.648),
])
def test_headlines_give_the_round(text, amount):
    assert guardrails.parse_funding_text(text)["amount_usd_m"] == pytest.approx(amount, abs=0.01)


def test_a_total_is_a_total():
    f = guardrails.parse_funding_text("Investopresto has raised a total of $296K over 3 funding rounds")
    assert f["total_usd_m"] == 0.296 and f["amount_usd_m"] is None


@pytest.mark.parametrize("text", [
    "Bird raises $450M in debt, headcount cut",
    "London-based Bound secures €45.72 million debt facility",
    "Capital F closes $17M debut fund with goal to back the female economy",
    "Overall, SignalZ and its competitors have raised over $847M in funding across 192 funding rounds",
    "Has $1.",
    "AI Security Firm Upwind Raises Funds at $3.",
    None, "",
])
def test_not_funding_or_not_this_company(text):
    f = guardrails.parse_funding_text(text)
    assert f["amount_usd_m"] is None and f["total_usd_m"] is None


def test_the_backfill_fills_only_empty_fields(tmp_path):
    db = tmp_path / "t.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE company (id INTEGER PRIMARY KEY, name TEXT, funding_evidence TEXT, "
                "funding_amount_usd_m FLOAT, funding_total_usd_m FLOAT, funding_announced TEXT, funding_stage TEXT)")
    con.execute("INSERT INTO company VALUES (1, 'Flam', 'Flam Bags $40 Mn To Offer', NULL, NULL, NULL, NULL)")
    con.execute("INSERT INTO company VALUES (2, 'Kept', 'Kept raises $9 million', 7.0, NULL, NULL, 'Seed')")
    con.commit()
    spec = importlib.util.spec_from_file_location("backfill_funding", ROOT / "scripts" / "backfill_funding.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["backfill_funding"] = mod
    spec.loader.exec_module(mod)
    todo = mod.plan(con)
    assert [(cid, fill) for cid, _, fill in todo] == [(1, {"amount_usd_m": 40.0})]   # 7.0 is never overwritten
