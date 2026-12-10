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


def test_only_likely_current_people_reach_the_public_copy():
    """2026-12-10 (his choice when the snapshot came to 236 MB): verified-current / likely-current people stay, the
    rest stay on his machine — unless a kept row (an email, a CSV batch) points at them."""
    con = sqlite3.connect(":memory:")
    con.execute("create table contact (id integer primary key, name text, affiliation text, quarantined int)")
    con.execute("create table email (id integer primary key, contact_id int)")
    con.execute("create table csv_batch_contact (batch_id int, contact_id int)")
    con.executemany("insert into contact values (?, ?, ?, ?)", [
        (1, "Verified", "verified-current", 0), (2, "Likely", "likely-current", 0), (3, "Unsure", "unconfirmed", 0),
        (4, "Generic", "generic", 0), (5, "Nothing", None, 0), (6, "Quarantined", "likely-current", 1),
        (7, "Mailed", "unconfirmed", 0), (8, "In a batch", "generic", 0)])
    con.execute("insert into email values (1, 7)")
    con.execute("insert into csv_batch_contact values (1, 8)")
    out = mdb.keep_current_people(con, {"contact", "email", "csv_batch_contact"})
    left = [r[0] for r in con.execute("select id from contact order by id")]
    assert left == [1, 2, 7, 8]
    assert out == {"people_before": 8, "people_left_out": 4, "people_kept": 4}


def test_no_affiliation_column_leaves_people_alone():
    con = sqlite3.connect(":memory:")
    con.execute("create table contact (id integer primary key, name text)")
    con.execute("insert into contact values (1, 'Old schema')")
    assert mdb.keep_current_people(con, {"contact"}) == {}
    assert con.execute("select count(*) from contact").fetchone()[0] == 1
