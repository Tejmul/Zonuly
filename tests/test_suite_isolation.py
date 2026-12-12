"""The suite never touches the database at the default path (2026-12-12)."""
from jobhunter import db
from jobhunter.outreach import ledger


def test_the_send_ledger_is_never_the_live_one():
    assert ledger.DB_PATH != db.DB_PATH


def test_the_research_cache_is_never_the_live_one():
    from jobhunter.research import cache

    assert cache.DB_PATH != db.DB_PATH
