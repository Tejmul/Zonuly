"""Fresher eligibility (jobhunter/fresher.py, review issue 1, 2026-12-05).

Every case is a real title and experience line from the scraped roles. Before the fix "fresher"
meant "the title is not senior", so Sarvam's Infrastructure Engineer ("2–5 years") and latch.bio's
PhD-level AI Biologist roles counted as fresher roles.
"""

from __future__ import annotations

import pytest
from sqlmodel import Session, SQLModel, create_engine

from jobhunter import fresher
from jobhunter.db import Job

F, N, U = fresher.FRESHER, fresher.NOT_FRESHER, fresher.UNKNOWN


@pytest.mark.parametrize("title,desc,status", [
    # --- the brief's evidence
    ("Infrastructure Engineer", "• 2–5 years in DevOps, SRE, infrastructure or backend engineering", N),        # Sarvam
    ("AI Biologist - Proteomics", "- PhD in proteomics, analytical chemistry, biochemistry, or a related field", N),  # latch.bio
    ("AI Neuroscientist", "- PhD or MD/PhD in neuroscience or a closely related field", N),                       # latch.bio
    # --- years: 0–1 is fresher, 2+ is not
    ("React.js Developer", "1+ year experience in React & Redux framework", F),
    ("Software Engineer, Ingestion Platform",
     "2+ years of software engineering experience in a production setting writing clean, maintainable code.", N),
    ("Data Engineer", "You have 3+ years of professional data engineering experience.", N),
    ("Software Engineer, Agentic AI Systems",
     "3–5 years of experience building and operating backend services and distributed systems in AWS.", N),
    ("Backend Engineer", "0-2 years of experience with Python or Go.", F),
    ("Embedded Infrastructure Engineer, Chanakya", "4–8 years in data infrastructure, data engineering or SRE.", N),
    # --- titles that say entry level
    ("SDE I - Backend", "", F),
    ("AI Platform Engineer, 2027 New Grad", "", F),
    ("Junior Full Stack Software Engineer", "", F),
    ("Software Engineer Intern (Winter 2027)", "", F),
    ("Trainee BI Developer", "", F),
    ("Architect - B.arch, Fresher", "", F),            # "Fresher" outranks the loose senior word
    # --- descriptions that say entry level
    ("AI/ML Engineer", "Seniority level: Entry level", F),
    ("Specialist - Data Engineering", "🎓 Level: Fresher / Entry level", F),
    ("Software Engineer", "We are hiring 2026 graduates for our Bengaluru team.", F),
    # --- senior titles, whatever the description says
    ("Senior Software Engineer", "0-2 years of experience", N),
    ("Lead Mobile Engineer (React Native)", "", N),
    ("Principal Forward Deployed Engineer", "", N),
    # --- scientists and PhDs: not fresher unless new grad
    ("Research Scientist - World Model", "Strong publication record.", N),
    ("Research Scientist, New Grad", "PhD in machine learning.", F),
    ("ML Engineer", "BS/MS/PhD in Computer Science or a related field. 1+ years building ML systems.", F),
    ("ML Engineer", "PhD preferred. No prior experience required.", F),
    # --- nothing stated: unknown, never fresher
    ("Backend Engineer", "Build APIs in Go. Work with a small team. Ship weekly.", U),
    ("Member of Technical Engineering", "", U),
    ("Software Engineer", None, U),
    # --- "junior" in a description is a senior's duty, not an entry bar
    ("Platform Engineer", "You will mentor junior engineers and own our Kubernetes platform.", U),
    ("Platform Engineer", "This is not an entry-level role. 5+ years of experience.", N),
])
def test_classify(title, desc, status):
    assert fresher.classify(title, desc).status == status


def test_the_reason_quotes_the_posting():
    v = fresher.classify("Infrastructure Engineer", "• 2–5 years in DevOps, SRE, infrastructure or backend engineering")
    assert v.why == "asks 2–5 years" and "2–5 years in DevOps" in v.quote


def test_a_phd_beside_a_lower_degree_is_not_required():
    assert fresher.required_phd("Bachelor's, Master's or PhD in Computer Science.") is None
    assert fresher.required_phd("PhD in proteomics or a related field") is not None


def test_every_stored_role_is_classified_and_reclassified_when_its_text_changes():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        j = Job(company_name="Sarvam AI", title="Infrastructure Engineer", url="u", fingerprint="f", source="t",
                description="2–5 years in DevOps or backend engineering.")
        s.add(j)
        s.commit()
        assert j.fresher == N and j.fresher_why.startswith("asks 2–5 years")
        j.description = "0-1 years of experience. New grads welcome."
        s.add(j)
        s.commit()
        assert j.fresher == F
        k = Job(company_name="Acme", title="Backend Engineer", url="u2", fingerprint="f2", source="t")
        s.add(k)
        s.commit()
        assert k.fresher == U
