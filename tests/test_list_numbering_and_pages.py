"""★ India: the hand-picked rows numbered with no gaps, the rest paged apart (review issue 10, 2026-12-05).

/lists/india-star was titled "Top 50" but showed 2,181 companies, its numbering skipped (a listed row
under the pay bar moved to another block) and the page rendered 500K+ characters.
"""

from __future__ import annotations

import pytest
from sqlmodel import Session, SQLModel, create_engine

from jobhunter import lists
from jobhunter.db import Company


@pytest.fixture()
def world(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'l.db'}")
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(lists, "get_session", lambda: Session(engine))
    monkeypatch.setattr(lists, "init_db", lambda: None)
    monkeypatch.setattr(lists, "load", lambda key: {"key": key, "name": "★ India", "title": "Top 50",
                                                   "include_cities": ["Bengaluru", "Hyderabad"]})
    with Session(engine) as s:
        for r in range(1, 6):
            s.add(Company(name=f"Listed {r}", city="Bengaluru", list_key="india-star", list_rank=r,
                          status="below_pay_bar" if r == 3 else None, status_reason="list: ₹6–18L" if r == 3 else None,
                          overrated=(r == 5), overrated_reason="publicly listed" if r == 5 else None))
        for i in range(120):
            s.add(Company(name=f"City co {i}", city="Hyderabad" if i % 2 else "Bengaluru", tier="prospect",
                          description="Payments API" if i == 7 else None))
        s.commit()
    return engine


def test_listed_rows_are_numbered_without_gaps_and_filtered_ones_stay(world):
    d = lists.rows("india-star")
    assert [r["n"] for r in d["listed"]] == [1, 2, 3, 4, 5]
    assert [r["name"] for r in d["listed"]] == [f"Listed {r}" for r in range(1, 6)]
    third, fifth = d["listed"][2], d["listed"][4]
    assert third["filtered_reason"] == "list: ₹6–18L"
    assert fifth["filtered_reason"].startswith("overrated")
    assert d["listed"][0]["filtered_reason"] is None
    assert all(not r["listed"] for r in d["more"])


def test_the_rest_is_paged_fifty_at_a_time(world):
    d = lists.rows("india-star")
    assert len(d["more"]) == 50 and d["more_page"] == {"page": 1, "per": 50, "pages": 3, "total": 120, "total_unfiltered": 120}
    last = lists.rows("india-star", page=3)
    assert len(last["more"]) == 20 and last["more_page"]["page"] == 3
    assert {r["id"] for r in d["more"]}.isdisjoint({r["id"] for r in last["more"]})


def test_the_rest_is_filtered_on_the_server(world):
    d = lists.rows("india-star", city="Hyderabad")
    assert d["more_page"]["total"] == 60 and all(r["city"] == "Hyderabad" for r in d["more"])
    d = lists.rows("india-star", q="payments")
    assert [r["name"] for r in d["more"]] == ["City co 7"]
