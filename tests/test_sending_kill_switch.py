"""2026-12-12 (Tejmul: "Is dryrun enforced in code, or only set in config?"): ZONULY_SENDING_DISABLED=1 — set on the
Oracle VM by every systemd unit and the env file — makes every send path refuse before it opens a connection,
whatever outreach.send_mode says."""

from __future__ import annotations

import importlib
import smtplib

import pytest

from jobhunter.outreach import gmail


@pytest.fixture()
def no_network(monkeypatch):
    def boom(*a, **kw):
        raise AssertionError("a mail connection was opened")
    monkeypatch.setattr(smtplib, "SMTP_SSL", boom)
    monkeypatch.setattr(smtplib, "SMTP", boom)
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "x" * 16)
    monkeypatch.setenv(gmail.SENDING_DISABLED_ENV, "1")


def test_gmail_send_refuses(no_network):
    with pytest.raises(gmail.SendingDisabled):
        gmail.send("someone@example.com", "hi", "body")
    assert issubclass(gmail.SendingDisabled, gmail.GmailNotConfigured)    # callers release the day's slot


def test_a_domain_inbox_refuses(no_network):
    from jobhunter.outreach import mailbox
    from jobhunter.outreach.inboxes import Inbox

    box = Inbox.__new__(Inbox)
    with pytest.raises(gmail.SendingDisabled):
        mailbox.send(box, "someone@example.com", "hi", "body")


def test_notification_mail_refuses(no_network):
    from email.message import EmailMessage

    from jobhunter import notify_bot

    with pytest.raises(gmail.SendingDisabled):
        notify_bot._smtp_send(EmailMessage())


def test_send_mode_is_forced_to_dryrun(monkeypatch):
    from jobhunter.outreach import sender

    monkeypatch.setenv(gmail.SENDING_DISABLED_ENV, "1")
    monkeypatch.setitem(sender._O, "send_mode", "gmail")
    try:
        assert importlib.reload(sender).SEND_MODE == "dryrun"
    finally:
        monkeypatch.delenv(gmail.SENDING_DISABLED_ENV)
        monkeypatch.undo()
        importlib.reload(sender)


def test_only_an_explicit_yes_turns_it_on(monkeypatch):
    monkeypatch.delenv(gmail.SENDING_DISABLED_ENV, raising=False)
    assert not gmail.sending_disabled()                 # the Mac does not set it
    for v, want in (("1", True), ("true", True), ("on", True), ("0", False), ("", False), ("no", False)):
        monkeypatch.setenv(gmail.SENDING_DISABLED_ENV, v)
        assert gmail.sending_disabled() is want
