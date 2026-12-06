"""Social brief P9.1–P9.3 (2026-12-06): the X lock-down, the resolver, the prefilter, the rules reading, the
confidence score, the model's schema and its rules fallback, and dedupe. No network."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from jobhunter import social
from jobhunter.classifiers import social_post_llm as llm
from jobhunter.classifiers import social_rules as rules
from jobhunter.db import SocialSignal
from jobhunter.research import company_resolver as resolver
from jobhunter.research import x_search

NOW = datetime(2026, 12, 6, 12, 0)


# ------------------------------------------------------------------ P9.1 X lock-down

def test_the_x_session_needs_the_switch_and_both_cookies(monkeypatch):
    """2026-12-06 evening: the logged-in X search is back (Tejmul), still behind research.x_session_enabled."""
    vals = {"X_AUTH_TOKEN": "a", "X_CT0": "b"}
    monkeypatch.setattr(x_search, "secret", lambda k: vals.get(k, ""))
    monkeypatch.setitem(x_search.CONFIG.setdefault("research", {}), "x_session_enabled", True)
    assert x_search.session_present() is True
    monkeypatch.setitem(x_search.CONFIG["research"], "x_session_enabled", False)
    assert x_search.session_present() is False
    out = x_search.search("we're hiring founding engineer")
    assert out["posts"] == [] and "no X session" in out["error"]
    monkeypatch.setitem(x_search.CONFIG["research"], "x_session_enabled", True)
    vals.pop("X_CT0")
    assert x_search.session_present() is False


def test_doctor_sees_the_x_cookies(monkeypatch):
    monkeypatch.setenv("X_AUTH_TOKEN", "a")
    monkeypatch.delenv("X_CT0", raising=False)
    monkeypatch.setattr(x_search, "secret", lambda k: "")
    assert x_search.cookies_present() == ["X_AUTH_TOKEN"]
    monkeypatch.delenv("X_AUTH_TOKEN")
    assert x_search.cookies_present() == []


def test_doctor_reports_the_x_session_and_does_not_fail(monkeypatch):
    import importlib.util
    import sys
    from pathlib import Path

    from typer.testing import CliRunner

    spec = importlib.util.spec_from_file_location("run_cli", Path(__file__).resolve().parents[1] / "scripts" / "run.py")
    run = importlib.util.module_from_spec(spec)
    sys.modules["run_cli"] = run
    spec.loader.exec_module(run)
    monkeypatch.setattr(x_search, "cookies_present", lambda: ["X_AUTH_TOKEN", "X_CT0"])
    monkeypatch.setattr(x_search, "session_present", lambda: True)
    monkeypatch.setattr(x_search, "budget", lambda: {"cap": 10, "used": 2, "left": 8})
    import jobhunter.llm as llm_mod
    import jobhunter.matcher as matcher_mod
    monkeypatch.setattr(llm_mod, "health", lambda: {"budget": {"day": {"spent_inr": 0, "cap_inr": 1}, "over_cap": False}})
    monkeypatch.setattr(matcher_mod, "counts", lambda: {})
    res = CliRunner().invoke(run.app, ["doctor"])
    assert res.exit_code == 0 and "X session on (read-only search, 2/10 today)" in res.output


# ------------------------------------------------------------------ P9.2 resolver

@pytest.mark.parametrize("url,ats,slug", [
    ("https://jobs.ashbyhq.com/acme/1234", "ashby", "acme"),
    ("https://boards.greenhouse.io/acme/jobs/55", "greenhouse", "acme"),
    ("https://job-boards.greenhouse.io/acme", "greenhouse", "acme"),
    ("https://jobs.lever.co/acme/abc-123", "lever", "acme"),
    ("https://apply.workable.com/acme/j/ABC/", "workable", "acme"),
    ("https://ats.rippling.com/acme/jobs", "rippling", "acme"),
    ("https://jobs.gem.com/acme", "gem", "acme"),
    ("https://acme.pinpointhq.com/postings/1", "pinpoint", "acme"),
    ("https://acme.teamtailor.com/jobs", "teamtailor", "acme"),
    ("https://acme.jobs.personio.de/job/1", "personio", "acme"),
    ("https://acme.breezy.hr/p/123", "breezy", "acme"),
    ("https://acme.bamboohr.com/careers/12", "bamboohr", "acme"),
    ("https://www.ycombinator.com/companies/acme/jobs/xyz", "yc", "acme"),
    ("https://wellfound.com/company/acme/jobs", "wellfound", "acme"),
])
def test_every_ats_link_resolves_without_a_model(url, ats, slug):
    r = resolver.resolve(f"We're hiring a backend engineer! {url}")
    assert (r.path, r.ats_type, r.ats_slug) == ("ats_link", ats, slug)


def test_a_bamboohr_host_that_is_not_careers_is_not_a_board():
    assert resolver.ats_of("https://acme.bamboohr.com/login") is None


@pytest.mark.parametrize("url", ["https://bit.ly/x", "https://linktr.ee/acme", "https://t.co/abc", "https://bsky.app/profile/x",
                                 "https://github.com/acme", "https://lnkd.in/xyz", "https://techcrunch.com/2026/acme"])
def test_shorteners_link_pages_and_platforms_are_never_a_company(url):
    assert resolver.company_domain(url) is None


def test_domain_from_the_post_then_from_the_bio():
    r = resolver.resolve("We're hiring engineers, see https://www.acme.ai/careers")
    assert (r.path, r.domain, r.job_url) == ("bio", "acme.ai", "https://www.acme.ai/careers")
    r = resolver.resolve("We're hiring a founding engineer, DMs open", bio_urls=["https://linktr.ee/x", "https://acme.dev"])
    assert (r.path, r.domain) == ("bio", "acme.dev")


def test_a_mention_resolves_through_the_accounts_profile():
    r = resolver.resolve("@acmehq is hiring backend engineers",
                         lookup_handle=lambda h: ["https://linktr.ee/a", "https://jobs.ashbyhq.com/acme"] if h == "acmehq" else [])
    assert (r.path, r.ats_type, r.ats_slug) == ("mention", "ashby", "acme")


def test_search_is_the_last_resort_and_must_fit_the_name():
    r = resolver.resolve("Acme is hiring", name="Acme", search=lambda q: ["https://news.site/x", "https://acme.io/careers"])
    assert (r.path, r.domain) == ("search", "acme.io")
    r = resolver.resolve("Acme is hiring", name="Acme", search=lambda q: ["https://unrelated.io"])
    assert not r.resolved


# ------------------------------------------------------------------ P9.3 prefilter (40+ posts)

KEEP = [
    "We're hiring a founding engineer! Remote worldwide. https://jobs.ashbyhq.com/acme",
    "We are hiring backend engineers to build our agents platform. DM me.",
    "I'm hiring a full-stack engineer for our seed-stage startup in Bengaluru",
    "Hiring a senior SRE — remote, US only. https://boards.greenhouse.io/acme",
    "Join our team: we're looking for an AI engineer who loves LLMs",
    "Looking for a frontend developer to join us, apply https://acme.io/careers",
    "Our first engineer hire! Founding engineer role, send me your github",
    "We raised a $4M seed round and are hiring engineers",
    "Forward deployed engineer, remote anywhere: https://jobs.lever.co/acme/1",
    "Launch HN: Acme (YC W26) — we're hiring platform engineers",
    "open roles: devops engineer, ML engineer — https://acme.ai/jobs",
    "#hiring backend developer (Go) remote India",
    "Series A done. Now hiring infra engineers. https://apply.workable.com/acme/",
    "Nous recrutons un développeur https://jobs.ashbyhq.com/acme",      # not English, but an ATS link
    "#getfedihired We are hiring a Rust developer, remote EU",
    "We're growing the team: hiring a mobile engineer (iOS)",
    "Pre-seed closed, we're hiring a founding full stack engineer",
    "DMs open — hiring a junior software engineer, remote APAC",
    "We're hiring SDE interns, stipend 50k/month https://acme.in/careers",
    "Acme is hiring data engineers, see https://acme.co/careers",
    "hiring for an applied AI engineer. https://www.ycombinator.com/companies/acme/jobs",
    "We're hiring — open roles https://acme.dev/join",
]
DROP = [
    ("#opentowork backend engineer with 2 years of experience", "a job seeker"),
    ("I'm looking for a job as a frontend developer, please share leads", "a job seeker"),
    ("Got laid off today. Hire me — full stack engineer", "a job seeker"),
    ("Recruiting on behalf of my client: senior Java developer, C2C", "a recruiter or agency"),
    ("Staffing agency hiring 50 developers now!", "a recruiter or agency"),
    ("We're hiring a founding engineer, equity-only for now", "unpaid or equity-only"),
    ("Unpaid internship: join our team as a developer", "unpaid or equity-only"),
    ("Airdrop live! We're hiring devs to the moon $PEPE", "crypto shilling"),
    ("Hiring freeze at big tech is brutal for engineers", "'hiring' in another sense"),
    ("Hiring managers should stop asking engineers for leetcode", "'hiring' in another sense"),
    ("Nobody is hiring junior engineers anymore", "'hiring' in another sense"),
    ("Layoffs everywhere, engineers are struggling", "'hiring' in another sense"),
    ("Wir suchen einen Entwickler für unser Team in Berlin, jetzt bewerben", "not English and no ATS link"),
    ("我们正在招聘工程师", "not English and no ATS link"),
    ("We're hiring a barista for our café", "no engineering role and no jobs link"),
    ("Hiring a plumber this weekend, anyone?", "no engineering role and no jobs link"),
    ("Just shipped a new feature for our agents platform", "no hiring / funding / launch intent"),
    ("Great talk on platform engineering at the meetup", "no hiring / funding / launch intent"),
    ("Engineers, what's your favourite editor?", "no hiring / funding / launch intent"),
    ("Here is my thread on LLM agents and evals", "no hiring / funding / launch intent"),
]


@pytest.mark.parametrize("text", KEEP)
def test_the_prefilter_keeps_hiring_and_funding_posts(text):
    k = rules.prefilter(text, resolver.links_in(text))
    assert k.keep, k.reason


@pytest.mark.parametrize("text,why", DROP)
def test_the_prefilter_drops_the_rest(text, why):
    k = rules.prefilter(text, resolver.links_in(text))
    assert not k.keep and k.reason == why


def test_there_are_at_least_40_prefilter_cases():
    assert len(KEEP) + len(DROP) >= 40


def test_a_firehose_sample_is_more_than_90_percent_dropped():
    chatter = [f"post {i}: coffee, cats, elections and football" for i in range(180)] + \
              [f"engineer musing {i}: tabs or spaces?" for i in range(10)]
    stream = chatter + KEEP[:10]
    kept = sum(rules.prefilter(t, resolver.links_in(t)).keep for t in stream)
    assert kept / len(stream) < 0.10


# ------------------------------------------------------------------ rules reading and confidence

def test_rules_reading():
    r = rules.classify("We're hiring a founding backend engineer, remote worldwide. Email me at a@acme.ai")
    assert r.signal_type == "hiring" and "backend" in r.roles and r.remote_scope == "global" and r.contact_mode == "email"
    assert rules.classify("Hiring SRE, remote US only").remote_scope == "region_locked"
    assert rules.classify("Hiring an engineer, remote from India").remote_scope == "india_ok"
    assert rules.classify("We raised a $3M seed round to build agents").signal_type == "funding"
    assert rules.classify("Launch HN: Acme, open source agents").signal_type == "launch"
    assert rules.classify("Hiring https://jobs.ashbyhq.com/acme", ["https://jobs.ashbyhq.com/acme"]).contact_mode == "ats"


def test_confidence_follows_the_table():
    t = "We're hiring a backend engineer, remote. We raised a seed round."
    score, why = rules.confidence(t, ats_link=True, domain=True, bio="Co-founder & CTO at Acme")
    assert score == 1.0 and len(why) == 6                       # .40+.20+.15+.10+.10+.05 = 1.00
    score, _ = rules.confidence("We're hiring an engineer", ats_link=False, domain=False)
    assert score == 0.0
    score, why = rules.confidence("hiring backend engineer", ats_link=True, domain=False, bio="Tech recruiter")
    assert score == pytest.approx(0.25) and any("−0.30" in w for w in why)


# ------------------------------------------------------------------ the model: schema and fallback

def _answer(posts):
    return SimpleNamespace(text=json.dumps({"posts": posts}), model="test/model:free")


def test_the_model_answer_is_validated():
    labels = llm.parse(json.dumps({"posts": [{"i": 1, "is_hiring": True, "company_domain": "https://www.Acme.ai/jobs",
                                              "roles": ["backend"], "remote_scope": "global", "confidence": 0.8}]}), 1)
    assert labels[0].company_domain == "acme.ai" and labels[0].roles == ["backend"]
    with pytest.raises(ValueError):
        llm.parse('{"posts": [{"i": 1, "remote_scope": "mars"}]}', 1)
    with pytest.raises(ValueError):
        llm.parse('{"posts": []}', 1)


def test_an_invalid_answer_is_retried_once_then_rules():
    calls = []

    def bad(prompt, system, **kw):
        calls.append(prompt)
        return SimpleNamespace(text="not json", model="m")
    labels, why = llm.label(["post"], complete=bad)
    assert labels is None and why.startswith("rules:") and len(calls) == 2


def test_rules_only_when_the_daily_budget_is_zero(monkeypatch):
    from jobhunter import openrouter

    monkeypatch.setattr(openrouter, "configured", lambda: True)
    monkeypatch.setattr(llm, "budget_left", lambda: 0)
    labels, why = llm.label(["We're hiring"])
    assert labels is None and "spent today" in why


# ------------------------------------------------------------------ ingest, dedupe, classify

@pytest.fixture()
def s(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 's.db'}")
    SQLModel.metadata.create_all(eng)
    with Session(eng) as session:
        yield session


def _post(uri, text, **kw):
    return social.Post(platform=kw.pop("platform", "mastodon"), uri=uri, text=text, posted_at=kw.pop("at", NOW), **kw)


def test_ingest_stores_kept_posts_once_and_rejects_weak_ones(s):
    posts = [_post("https://hachyderm.io/@a/1", "We're hiring a backend engineer, remote! https://jobs.ashbyhq.com/acme"),
             # the same toot federated to another server keeps its canonical uri
             _post("https://hachyderm.io/@a/1", "We're hiring a backend engineer, remote! https://jobs.ashbyhq.com/acme"),
             _post("https://mas.to/@b/2", "We're hiring an engineer"),                        # no evidence
             _post("https://mas.to/@c/3", "coffee and cats")]
    n = social.ingest("mastodon", posts, session=s)
    assert (n.seen, n.kept, n.stored, n.duplicate, n.rejected) == (4, 3, 2, 1, 1)
    rows = {r.post_uri: r for r in s.exec(select(SocialSignal)).all()}
    good = rows["https://hachyderm.io/@a/1"]
    assert (good.status, good.ats_type, good.ats_slug, good.resolution_path) == ("new", "ashby", "acme", "ats_link")
    assert good.confidence >= 0.65
    weak = rows["https://mas.to/@b/2"]
    assert weak.status == "rejected" and "confidence" in weak.reject_reason
    again = social.ingest("mastodon", posts[:1], session=s)
    assert again.stored == 0 and again.duplicate == 1


def test_same_company_inside_14_days(s):
    for i, days in enumerate((0, 5, 20)):
        s.add(SocialSignal(platform="bluesky", post_uri=f"at://{i}", posted_at=NOW - timedelta(days=days), text="x",
                           signal_type="hiring", confidence=0.6, company_domain="acme.ai"))
    s.commit()
    assert len(social.same_company(s, "acme.ai", now=NOW)) == 2
    assert social.same_company(s, None, now=NOW) == []


def test_classify_pending_labels_then_falls_back_to_rules(s, monkeypatch):
    monkeypatch.setattr(social, "get_session", lambda: s)
    monkeypatch.setattr(s, "close", lambda: None)
    monkeypatch.setattr(social, "init_db", lambda: None)
    monkeypatch.setattr(llm, "BATCH", 2)
    for i in range(4):
        s.add(SocialSignal(platform="hn", post_uri=f"hn:{i}", posted_at=NOW, signal_type="hiring", confidence=0.6,
                           text=f"Acme | Backend engineer | Remote | acme{i}.ai"))
    s.commit()
    answers = iter([[llm.PostLabel(i=1, is_hiring=True, company_domain="acme0.ai", roles=["backend"],
                                   remote_scope="global"),
                     llm.PostLabel(i=2, is_hiring=False, is_funding=False)]])

    def fake(texts):
        try:
            return next(answers), "test/model:free"
        except StopIteration:
            return None, "rules: social.llm_daily_calls (40) spent today"
    out = social.classify_pending(label=fake)
    assert (out["labelled"], out["rules"], out["calls"]) == (2, 2, 1)
    rows = {r.post_uri: r for r in s.exec(select(SocialSignal)).all()}
    assert rows["hn:0"].company_domain == "acme0.ai" and rows["hn:0"].llm_model == "test/model:free"
    assert rows["hn:1"].status == "rejected" and "model" in rows["hn:1"].reject_reason
    assert rows["hn:2"].llm_model == "rules" and rows["hn:3"].llm_model == "rules"


def test_the_model_cannot_invent_a_domain(s):
    sig = SocialSignal(platform="hn", post_uri="hn:x", posted_at=NOW, text="We're hiring engineers", signal_type="hiring",
                       confidence=0.5)
    social._apply_label(sig, llm.PostLabel(i=1, is_hiring=True, company_domain="madeup.ai"), "m")
    assert sig.company_domain is None
