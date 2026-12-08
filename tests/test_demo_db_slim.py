"""2026-12-08 (his choice "1"): the public snapshot leaves out the old lane's long explanations — job.selection_why and
companydecision.why — and keeps every row, score and verdict."""

from __future__ import annotations

import importlib.util
import sqlite3

from jobhunter import ROOT

_spec = importlib.util.spec_from_file_location("make_demo_db", ROOT / "scripts" / "make_demo_db.py")
mdb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mdb)


def test_the_explanations_go_and_the_rows_stay():
    con = sqlite3.connect(":memory:")
    con.execute("create table job (id integer primary key, description text, selection_why text, selection_score real,"
                " is_senior int, closed_at text, fresher text, eligibility_level text)")
    con.execute("create table companydecision (company_id int, verdict text, p_offer real, why text)")
    con.execute("insert into job values (1, 'text', '{\"terms\": []}', 41.5, 0, null, 'fresher', 'fresher')")
    con.execute("insert into companydecision values (7, 'target', 0.12, '{\"questions\": {}}')")
    out = mdb.slim(con, {"job", "companydecision"})
    assert out["selection_why_dropped"] == 1 and out["decision_why_dropped"] == 1
    assert con.execute("select description, selection_why, selection_score from job").fetchone() == ("text", None, 41.5)
    assert con.execute("select verdict, p_offer, why from companydecision").fetchone() == ("target", 0.12, None)
