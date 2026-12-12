"""2026-12-12, Tejmul ("Yes, set send_mode: dryrun"): ZoNuLy does not send — his n8n does (master brief). Turning
live sending back on is his decision; this test makes it a deliberate one."""

from jobhunter.outreach import sender


def test_zonuly_does_not_send_mail():
    assert sender.SEND_MODE == "dryrun"
