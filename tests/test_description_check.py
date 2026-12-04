"""A description must say what the company does (review issue 4, 2026-12-05).

Each case is a description that was stored and shown. guardrails.description is the rule every
writer (set_description) and the recheck pass through.
"""

from __future__ import annotations

import pytest

from jobhunter import fill, guardrails


@pytest.mark.parametrize("name,domain,text,reason", [
    ("latch.bio", "latch.bio", "SEP2026TxBench-Oligonucleotide Discovery: Benchmarking AI Agents on Experimentally "
     "Grounded Decisions in the Discovery of Oligonucleotides", "a paper title"),
    ("Namespace", "namespace.com", "Founded in 2002, with their headquarters in Luxembourg, EuroDNS is one of "
     "Europe’s leading domain name registrars and hosting providers.", "about another company"),
    ("Magentic", "magentic.com", "5 lessons on driving digital worker adoption from global manufacturers", "a blog or article title"),
    ("Scarlet", "scarlet.cc", "“We’ve been amazed by Scarlet. We simply couldn't have found a better Notified Body. "
     "Their support throughout was incredible.”", "a quote or testimonial"),
    ("Clera", "getclera.com", "Based on your profile, here are 2 roles you’re a strong fit for", "app or button text"),
    ("Roomote", "roomote.dev", "Information on valuation, funding, cap tables, investors, and executives for Roomote.",
     "does not say what the company does"),
    ("Andco", "andco.ai", "Andco's latest round of $500k is below the median round in Artificial Intelligence.",
     "does not say what the company does"),
    ("Qumu", "qumu.com", "Frequently Asked Questions How much funding has Qumu raised?", "does not say what the company does"),
    ("Working Nomads", "workingnomads.com", "Mercury is a financial technology company that primarily focuses on "
     "providing banking services tailored to startups.", "about another company"),
])
def test_not_a_description(name, domain, text, reason):
    chk = guardrails.description(text, name=name, domain=domain, strict=False)
    assert not chk and chk.reason.startswith(reason)


@pytest.mark.parametrize("name,domain,text", [
    ("LandConnect", "landconnect.org", "LandConnect turns idle public land into funded, climate-ready community opportunities."),
    ("Anysphere", "cursor.com", "Cursor is an AI code editor built to make developers extraordinarily productive."),
    ("HealthifyMe", "healthifyme.com", "Healthify provides smart meal plans personalized by expert nutritionists and workout plans."),
    ("Innate", "innate.bot", "MARS is an open-source general-purpose robot running a complete AI stack for homes and labs."),
    ("Acme AI", "acme.ai", "Acme AI builds voice agents for Indian languages used by banks and hospitals."),
])
def test_real_descriptions_pass(name, domain, text):
    assert guardrails.description(text, name=name, domain=domain, strict=False)


def test_the_homepage_meta_outranks_the_about_page():
    ok = guardrails.Check(True, "Acme AI builds voice agents for Indian languages used by banks and hospitals.")
    home = fill._rank(fill.Cand(ok.value, "meta", "https://acme.ai"), ok, "Acme AI", "acme.ai")
    about = fill._rank(fill.Cand(ok.value, "about:meta", "https://acme.ai/about"), ok, "Acme AI", "acme.ai")
    para = fill._rank(fill.Cand(ok.value, "paragraph", "https://acme.ai"), ok, "Acme AI", "acme.ai")
    assert home < about < para
