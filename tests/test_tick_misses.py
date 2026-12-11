"""2026-12-11: a company with no careers page, no website on file, or nothing found by search is an answer, not a
scraper failure. Health read tick.careers as failing in 95% of runs and tick.facts_keyless in 99% on these alone."""

from unittest import mock

from jobhunter import careers, runs, tick


def test_outcome_sorts_answers_caps_and_failures():
    assert careers.outcome("no careers page found") == "missed"
    assert careers.outcome("no website on file") == "missed"
    assert careers.outcome("model budget") == "deferred"
    assert careers.outcome("site unreachable") == "failed"
    assert careers.outcome("board unreachable: HTTP 429") == "failed"
    assert careers.outcome("RuntimeError: boom") == "failed"


def test_a_careers_pass_counts_only_real_failures_as_errors():
    lines = {1: {"id": 1, "error": "no careers page found"}, 2: {"id": 2, "error": "no website on file"},
             3: {"id": 3, "error": "model budget"}, 4: {"id": 4, "error": "site unreachable"},
             5: {"id": 5, "careers_url": "https://x.example/careers", "via": "path", "found": 2, "inserted": 1}}
    with mock.patch.object(careers, "pending", return_value=list(lines)), \
            mock.patch.object(careers, "run_company", side_effect=lambda cid, **kw: lines[cid]):
        out = careers.run(limit=5, concurrency=1)
    assert out["missed"] == {"no careers page found": 1, "no website on file": 1}
    assert out["deferred"] == {"model budget": 1}
    assert out["failed"] == {"site unreachable": 1}
    rec = _absorbed({k: v for k, v in out.items() if k != "lines"})
    assert rec.errors == 1


def test_a_careers_pass_of_misses_alone_is_ok():
    lines = {1: {"id": 1, "error": "no careers page found"}, 2: {"id": 2, "error": "no website on file"}}
    with mock.patch.object(careers, "pending", return_value=list(lines)), \
            mock.patch.object(careers, "run_company", side_effect=lambda cid, **kw: lines[cid]):
        out = careers.run(limit=2, concurrency=1)
    rec = _absorbed({k: v for k, v in out.items() if k != "lines"})
    assert rec.errors == 0 and rec.status() == "ok"


def test_facts_misses_are_not_errors_but_channel_failures_are():
    res = [{"company": "A", "error": "no result about this company", "miss": True},
           {"company": "B", "description": "makes things"},
           {"company": "C", "error": "HTTP 429", "channel": True}]
    c = tick._count(res)
    assert c == {"companies": 3, "described": 1, "story": 0, "funding": 0, "missed": 1, "errors": 1}
    assert _absorbed(c).errors == 1
    assert _absorbed(tick._count(res[:2])).status() == "ok"


def _absorbed(summary: dict) -> runs.Run:
    """A Run (not saved anywhere) that has absorbed `summary`, as tick._step does."""
    return runs.Run("tick.test", kind="enrich").absorb(summary)
