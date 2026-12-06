"""2026-12-06: Yahoo's public results page as the first keyless search engine — the LinkedIn people search
had found 0–1 people a day once Jina's DDG route (403), Startpage (empty) and the Exa MCP (rate-limited) all
stopped answering. No network."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from jobhunter.contacts import linkedin_public as lp
from jobhunter.research import backends, web


def _hit(target: str, title: str, snippet: str, works: str | None = None) -> str:
    facts = (f'<ul class="compInfo"><li><label class="fw-400 fc-141414" >Works For:</label> {works}</li></ul>'
             if works else "")
    return (f'<li><div class="dd algo algo-sr relsrch Sr" data-yga="{{}}"><div class="compTitle options-toggle">'
            f'<a class="d-ib" target="_blank" href="https://r.search.yahoo.com/_ylt=A;_ylu=B/RV=2/RE=1/RO=10/'
            f'RU={target}/RK=2/RS=xyz-"><div><span>LinkedIn</span></div><h3 class="title"><span>{title}</span>'
            f'</h3></a></div><div class="compText aAbs"><p><span class="fc-smoke">Dec 11, 2025 · </span> {snippet}'
            f'</p></div><div class="grp">{facts}</div></li>')


PAGE = ("<html><body><ol>"
        + _hit("https%3a%2f%2fwww.linkedin.com%2fin%2fpiotr-k-123", "Piotr Kozikowski - AI Engineer at Airbyte | LinkedIn",
               "AI <b>Engineer</b> at Airbyte &middot; building connectors", works="Airbyte")
        + _hit("https%3a%2f%2fin.linkedin.com%2fin%2fasha-rao", "Asha Rao - Ex-Airbyte, now at Acme | LinkedIn",
               "Formerly at Airbyte")
        + _hit("https%3a%2f%2fsearch.yahoo.com%2fads%2fx", "Sponsored", "an ad")
        + "</ol></body></html>")


def test_yahoo_is_the_first_keyless_engine():
    assert web.KEYLESS[0] == "yahoo" and backends.routes("web_search")[0] == "yahoo"


def test_the_results_page_is_parsed_and_redirects_unwrapped():
    rs = web._parse_yahoo(PAGE, 10)
    assert [r.url for r in rs] == ["https://www.linkedin.com/in/piotr-k-123", "https://in.linkedin.com/in/asha-rao"]
    assert rs[0].title == "Piotr Kozikowski - AI Engineer at Airbyte | LinkedIn"
    assert rs[0].snippet.startswith("AI Engineer at Airbyte · building connectors")   # date dropped, entities read
    assert rs[0].snippet.endswith("Experience: Airbyte")                              # the Works For fact
    assert rs[0].source == "yahoo"


def test_yahoo_hits_feed_the_linkedin_people_parser():
    people = lp.people_from_results([r.as_dict() for r in web._parse_yahoo(PAGE, 10)], "Airbyte", "airbyte.com")
    assert [p["name"] for p in people] == ["Piotr Kozikowski"]                        # the former employee is not
    assert people[0]["url"] == "https://www.linkedin.com/in/piotr-k-123"


@pytest.fixture()
def fresh(monkeypatch, tmp_path):
    monkeypatch.setitem(web._kl_state, "yahoo", {"fails": 0, "cool_until": 0.0})
    monkeypatch.setattr(web, "_YAHOO_GAP_S", 0)
    monkeypatch.setattr(web, "_YAHOO_PACE", tmp_path / "yahoo.pace")
    monkeypatch.setattr(web.time, "sleep", lambda s: None)
    monkeypatch.setattr(web.channels, "record", lambda *a, **k: None)
    web._errors.clear()


def test_one_retry_after_a_500(monkeypatch, fresh):
    answers = [SimpleNamespace(status_code=500, text=""), SimpleNamespace(status_code=200, text=PAGE)]
    monkeypatch.setattr(web.httpx, "get", lambda *a, **k: answers.pop(0))
    assert len(web._yahoo_search('"Airbyte" engineer site:linkedin.com/in', 10, 5)) == 2


def test_a_500_rests_yahoo_at_once_for_every_process(monkeypatch, fresh, tmp_path):
    """2026-12-06: Yahoo's 500 is its throttle — the people run kept knocking and stayed blocked."""
    calls = []

    def get(*a, **k):
        calls.append(1)
        return SimpleNamespace(status_code=500, text="")

    monkeypatch.setattr(web.httpx, "get", get)
    assert web._yahoo_search("q", 10, 5) == [] and len(calls) == 2                    # one retry, then rest
    assert web._kl_cooling("yahoo")
    assert web._yahoo_search("q", 10, 5) == [] and len(calls) == 2                    # resting: no request
    nxt = float((tmp_path / "yahoo.pace").read_text())
    assert nxt - web.time.time() > web._YAHOO_BLOCK_S - 5                              # other processes wait too


def test_a_404_counts_toward_the_three_failure_rest(monkeypatch, fresh):
    monkeypatch.setattr(web.httpx, "get", lambda *a, **k: SimpleNamespace(status_code=404, text=""))
    for _ in range(3):
        assert web._yahoo_search("q", 10, 5) == []
    assert web._kl_cooling("yahoo")


def test_the_pace_file_spaces_processes(monkeypatch, fresh, tmp_path):
    slept = []
    monkeypatch.setattr(web, "_YAHOO_GAP_S", 12)
    monkeypatch.setattr(web.time, "sleep", slept.append)
    web._yahoo_turn()
    web._yahoo_turn()                                    # a second caller (any process) must wait its gap
    assert slept and 11 < slept[0] <= 12.1


def test_yahoo_is_kept_for_linkedin_profile_searches(monkeypatch, fresh):
    monkeypatch.setattr(web, "PEOPLE_ENGINES", True)          # P10.2: off by default; the routing still holds
    asked = []
    monkeypatch.setattr(web, "_yahoo_search", lambda q, l, t: asked.append(q) or [])
    monkeypatch.setattr(web, "_jina_ddg_search", lambda q, l, t: [])
    monkeypatch.setattr(web, "_jina_startpage_search", lambda q, l, t: [])
    web.search("Acme funding round", only=("yahoo", "jina-ddg"), fresh=True)
    web.search('"Acme" engineer site:linkedin.com/in', only=("yahoo", "jina-ddg"), fresh=True)
    assert asked == ['"Acme" engineer site:linkedin.com/in']
