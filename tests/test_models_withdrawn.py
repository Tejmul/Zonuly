"""OpenRouter withdrew our free models (2026-12-12: no model call had succeeded since 2026-11-24).

Each launchd tick is a new process, so the in-process _DEAD set forgot every withdrawn model and every tick spent a
request on each of them — ~30 a day, all failures — and the hourly audit never saw enough in one hour to alert.
"""
from datetime import datetime, timedelta, timezone

import pytest

from jobhunter import audit, openrouter as o
from jobhunter import CONFIG


def _fail(model, error, ts=None):
    o._record(alias="cheap", model=model, purpose="t", ok=False, error=error)
    if ts:
        with o._conn() as c:
            c.execute("UPDATE llm_call SET ts=? WHERE model=?", (ts, model))
            c.commit()


def test_a_model_withdrawn_today_is_skipped_without_a_request(monkeypatch):
    monkeypatch.setattr(o, "ALIASES", {"cheap": ["a/gone:free", "b/gone:free", "c/live:free"]})
    _fail("a/gone:free", "404: a/gone:free is no longer available on OpenRouter: no provider serves this model")
    _fail("b/gone:free", "404: This model is unavailable for free. The paid version is available now")
    called = []

    def one(prompt, system, *, model_id, **k):
        called.append(model_id)
        return "answer"

    monkeypatch.setattr(o, "_complete_one", one)
    assert o.complete("hi", alias="cheap") == "answer"
    assert called == ["c/live:free"]


def test_a_refusal_of_one_call_or_a_busy_model_is_not_withdrawn():
    _fail("x/busy:free", "429: Provider returned error")
    _fail("y/fmt:free", "404: No endpoints found that support response_format")
    assert o._withdrawn_today() == set()


def test_yesterdays_withdrawal_is_tried_again_today():
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).replace(tzinfo=None).isoformat()
    _fail("a/gone:free", "404: a/gone:free is no longer available on OpenRouter", ts=yesterday)
    assert o._withdrawn_today() == set()


def test_every_model_withdrawn_spends_nothing_and_says_what_to_do(monkeypatch):
    monkeypatch.setattr(o, "ALIASES", {"cheap": ["a/gone:free"]})
    _fail("a/gone:free", "404: a/gone:free is no longer available on OpenRouter")
    monkeypatch.setattr(o, "_complete_one", lambda *a, **k: pytest.fail("no request may be made"))
    with pytest.raises(o.LLMUnavailable, match="models list --free"):
        o.complete("hi", alias="cheap")


def test_a_day_without_one_successful_call_is_an_alert():
    quiet_hour = {"ok": 0, "fail": 2}
    alerts = audit.stall_check(progress_last_hour=1, tick_ran=True, channel_rates={}, openrouter=quiet_hour,
                               openrouter_day={"ok": 0, "fail": 30})
    assert any("no successful call in 24 h" in a for a in alerts)
    assert not audit.stall_check(progress_last_hour=1, tick_ran=True, channel_rates={}, openrouter=quiet_hour,
                                 openrouter_day={"ok": 1, "fail": 30})


def test_every_configured_model_is_free_and_none_is_one_withdrawn_on_2026_12_12():
    withdrawn = {"poolside/laguna-s-2.1:free", "nvidia/nemotron-3-super-120b-a12b:free",
                 "dots-studio/dots-3-note-preview:free", "apodex/apodex-1.1-mini:free"}
    aliases = CONFIG["openrouter"]["aliases"]
    assert {"cheap", "judge", "writer"} <= set(aliases)
    for alias, chain in aliases.items():
        assert chain, alias
        for m in chain:
            assert m.endswith(":free") and m not in withdrawn, (alias, m)
