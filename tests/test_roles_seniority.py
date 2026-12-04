"""Senior people are not labelled "Software engineer, SDE 1-3" (review issue 2, 2026-12-05).

Sarvam's "Principal Forward Deployed Engineer" and "Senior Machine Learning Engineer" were
`engineer`: the senior pattern needed the senior word right beside a short list of nouns. The title
is now read in the brief's order, senior words before the generic "engineer" rule.
"""

from __future__ import annotations

import pytest

from jobhunter.contacts import roles


@pytest.mark.parametrize("title,bucket", [
    # the brief's evidence
    ("Principal Forward Deployed Engineer", "senior_engineer"),
    ("Senior Machine Learning Engineer", "senior_engineer"),
    # senior words anywhere in an engineering title
    ("Staff Software Engineer", "senior_engineer"),
    ("Sr. Backend Developer", "senior_engineer"),
    ("Founding Engineer", "senior_engineer"),
    ("Lead Data Scientist", "senior_engineer"),
    ("Tech Lead", "senior_engineer"),
    ("Solutions Architect", "senior_engineer"),
    ("Senior Infra Engineer @ Tag1", "senior_engineer"),
    ("Principal Software and Data Engineer at @zalando", "senior_engineer"),
    ("Senior Member of Technical Staff", "senior_engineer"),
    ("SDE 3", "senior_engineer"),
    # engineers, SDE 1-3
    ("Software Engineer", "engineer"),
    ("SDE 2", "engineer"),
    ("Machine Learning Engineer", "engineer"),
    ("Member of Technical Staff", "engineer"),       # MTS: "staff" is not a level here
    # founders and managers come first
    ("Co-founder & CTO", "founder"),
    ("Founder, Senior Engineer", "founder"),
    ("Head of Engineering", "eng_manager"),
    ("Senior Director of Technology", "eng_manager"),
    ("VP, Platform Engineering", "eng_manager"),
    ("Engineering Manager", "eng_manager"),
    # recruiters are never engineers, whatever their level
    ("Senior Technical Recruiter", "tech_recruiter"),
    ("Senior Recruiter", "recruiter"),
    ("Talent Acquisition Lead", "recruiter"),
    # everything else
    ("Head of Sales", "other"),
    ("Product Designer", "other"),
    ("Lead Generation Specialist", "other"),
])
def test_title_bucket(title, bucket):
    assert roles.classify(title).role_class == bucket


def test_a_senior_word_in_a_bio_promotes_nobody():
    v = roles.classify(None, bio="Reports to the senior leadership team. Software engineer on payments.")
    assert v.role_class == "engineer"


def test_mts_has_no_staff_seniority():
    assert roles.classify("Member of Technical Staff").seniority is None
    assert roles.classify("Principal Forward Deployed Engineer").seniority == "staff"


@pytest.mark.parametrize("title,bucket", [
    ("Hi! I'm Zair and I'm a Senior Technical Writer. I specialize in creating docs for engineers", "other"),
    ("Senior Manager, Software Engineering", "eng_manager"),
    ("Cloud Ops Engineer II at @aws | ex @Google DSC Lead & TC member", "engineer"),
    ("DevOps Lead | Certified Amazon-SAA", "senior_engineer"),
    ("### Platform Engineering Lead - [Oklo Inc]", "senior_engineer"),
])
def test_a_senior_word_must_sit_beside_the_engineering_word(title, bucket):
    assert roles.classify(title).role_class == bucket


def test_head_of_a_non_technical_team_is_not_an_engineering_manager():
    assert roles.classify("Head of Design and Research at Person Centred Software Ltd").role_class != "eng_manager"
    assert roles.classify("Head of AI Research").role_class == "eng_manager"


@pytest.mark.parametrize("title,bucket", [
    ("Manager Business Development at Fropcorn", "other"),
    ("Manager-Vendor Development at Oben Electric", "other"),
    ("Manager of Application Development", "eng_manager"),
    ("Manager, Web Development, Web Development Services", "eng_manager"),
])
def test_development_means_software_development(title, bucket):
    assert roles.classify(title).role_class == bucket


@pytest.mark.parametrize("title,bucket", [
    ("Manager, Data Engineering at Demandbase", "eng_manager"),
    ("Manager - Site Reliability Engineering", "eng_manager"),
    ("Manager Machine Learning Engineering at Metropolis", "eng_manager"),
    ("Manager Java Development, Applications Development", "eng_manager"),
    ("General Manager at TGH Software Solutions Pvt", "other"),
    ("Industry Segment Manager - Sales Export Manager - Key Account Manager", "other"),
])
def test_a_manager_of_an_engineering_team(title, bucket):
    assert roles.classify(title).role_class == bucket
