"""P10.3 (2026-12-07): the role gate widened to early career. The last CSV had 15 rows while 3,794 found
addresses passed every other filter — the gate, not the names, was the bottleneck. Pure: no DB, no network."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from jobhunter import fresher
from jobhunter.fresher import EARLY_CAREER as E, FRESHER as F, NOT_ELIGIBLE as N

CASES = [
    # the brief's four
    ("Software Engineer II", "", N),
    ("Software Engineer", "You have 3+ years of professional software engineering experience.", N),
    ("Associate Software Engineer", "", E),
    ("Lead Engineer", "", N),
    # early-career titles
    ("SDE-1", "", F),
    ("SDE I, Payments", "", F),
    ("Software Engineer I", "", F),
    ("Junior Backend Developer", "", F),
    ("Associate Engineer, Platform", "", E),
    ("Associate Software Developer", "", E),
    ("New Grad Software Engineer 2026", "", F),
    ("Graduate Engineer Trainee - Software", "", F),
    ("Early Career Software Engineer", "", F),
    ("Entry Level Full Stack Developer", "", F),
    ("Software Apprentice", "", F),
    ("Software Engineer Intern", "", F),
    # plain titles: eligible unless the posting asks 3+ years
    ("Software Engineer", "Build our APIs in Go and Postgres.", E),
    ("Software Engineer", "", N),                    # no text read: nobody has seen the bar
    ("Backend Engineer", "Work on our Go services. 2+ years of experience building APIs.", E),
    ("Full-stack Engineer", "React and Node. You enjoy shipping fast.", E),
    ("AI Engineer", "Build LLM agents and evals.", E),
    ("ML Engineer", "Train and deploy ranking models.", E),
    ("Frontend Developer", "TypeScript, React.", E),
    ("Software Engineer, Backend", "Minimum of 4 years of backend experience.", N),
    ("AI Engineer", "5+ years of experience in machine learning.", N),
    ("Full Stack Engineer", "We need 3-5 years of experience with Django.", N),
    # descriptions that open the role
    ("Backend Engineer", "0-2 years of experience with Python.", F),
    ("Software Engineer", "1-2 years of experience is ideal.", F),
    ("Platform Engineer", "Up to 2 years of experience; recent graduates welcome.", F),
    ("Software Engineer II", "Up to 2 years of experience required.", E),
    ("Data Engineer", "Recent graduate with a CS degree.", F),
    # kept out: senior words
    ("Senior Software Engineer", "", N),
    ("Sr. Backend Engineer", "", N),
    ("SSE - Platform", "", N),
    ("Staff Engineer", "", N),
    ("Principal ML Engineer", "", N),
    ("Engineering Manager", "", N),
    ("Solutions Architect", "", N),
    ("Head of Engineering", "", N),
    ("Director, Software Engineering", "", N),
    ("VP of Engineering", "", N),
    ("Tech Lead, Payments", "", N),
    # kept out: higher levels without an opening line
    ("SDE-2", "", N),
    ("SDE 3", "", N),
    ("Software Engineer III", "", N),
    # kept out: hardware, non-software, PhD
    ("Hardware Engineer", "", N),
    ("Firmware Engineer", "", N),
    ("FPGA Design Engineer", "", N),
    ("Mechanical Engineer", "", N),
    ("Embedded Systems Engineer", "", N),
    ("Account Executive", "", N),
    ("Marketing Intern", "", N),
    ("Research Scientist", "", N),
    ("Machine Learning Engineer", "A PhD in Computer Science is required.", N),
]


@pytest.mark.parametrize("title,desc,want", CASES)
def test_the_level_of_a_role(title, desc, want):
    assert fresher.level(title, desc) == want, fresher.classify(title, desc)


def test_there_are_forty_cases_or_more():
    assert len(CASES) >= 40


def test_a_dropped_description_keeps_its_years_through_the_stored_verdict():
    # P0.2: the text was read once and dropped; "asks 3+ years" on fresher_why still keeps the role out
    assert fresher.level("Backend Engineer", None, fresher.NOT_FRESHER, "asks 3+ years — “3+ years of Go”") == N
    assert fresher.level("Backend Engineer", None, fresher.NOT_FRESHER, "asks 2+ years — “2+ years”") == E
    assert fresher.level("Backend Engineer", None, fresher.UNKNOWN, "no experience level stated") == E


def test_eligible_reads_the_stored_level_and_falls_back_when_missing():
    assert fresher.eligible(SimpleNamespace(eligibility_level=E, title="Backend Engineer", fresher="unknown"))
    assert not fresher.eligible(SimpleNamespace(eligibility_level=N, title="Backend Engineer", fresher="unknown"))
    unlevelled = SimpleNamespace(eligibility_level=None, title="Associate Software Engineer", fresher="unknown",
                                 fresher_why="no experience level stated")
    assert fresher.eligible(unlevelled)


def test_the_switch_lets_a_plain_title_through_without_text(monkeypatch):
    monkeypatch.setattr(fresher, "PLAIN_NEEDS_TEXT", False)
    assert fresher.level("Software Engineer", "") == E
    assert fresher.level("Senior Software Engineer", "") == N
