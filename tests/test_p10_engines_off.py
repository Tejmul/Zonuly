"""P10.2 (2026-12-07): search-engine LinkedIn people discovery is off by default — the engines' 403 / 429 since
12-04 are their terms being enforced. No network."""

from __future__ import annotations

from jobhunter import health
from jobhunter.contacts import linkedin_public as lp
from jobhunter.research import web


def test_off_by_default_in_config():
    assert web.PEOPLE_ENGINES is False


def test_a_linkedin_people_query_reaches_no_engine(monkeypatch):
    called = []
    for name in ("_yahoo_search", "_jina_ddg_search", "_jina_startpage_search", "_exa_api_search"):
        monkeypatch.setattr(web, name, lambda *a, **k: called.append(1) or [])
    monkeypatch.setattr(web, "_exa_mcp_call", lambda *a, **k: called.append(1) or "")
    r = web.search('"Airbyte" engineer site:linkedin.com/in', fresh=True)
    assert r["policy"] and r["error"] == web.POLICY_ERROR and not called


def test_other_searches_still_run(monkeypatch):
    monkeypatch.setattr(web, "_jina_ddg_search", lambda q, l, t: [web.SearchResult(url="https://a.dev", title="A",
                                                                                     snippet="", source="jina-ddg")])
    r = web.search("Airbyte engineering blog", only=("jina-ddg",), fresh=True)
    assert r["results"] and not r.get("policy")


def test_the_people_search_says_disabled_by_policy():
    people, via, err = lp._search("Airbyte", '"Airbyte" engineer site:linkedin.com/in', 5)
    assert people == [] and via == "policy" and "disabled by policy" in err


def test_the_scrapers_page_lists_the_engines_as_disabled_by_policy(monkeypatch):
    rows = health.policy_off()
    assert {r["source"] for r in rows} >= {"people_search.yahoo", "people_search.jina-ddg", "people_search.exa-mcp"}
    assert all(r["status"] == "grey" and "disabled by policy" in r["reasons"][0] for r in rows)
    monkeypatch.setattr(web, "PEOPLE_ENGINES", True)
    assert health.policy_off() == []
