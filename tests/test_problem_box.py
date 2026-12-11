"""2026-12-12 (his ask: the problem box): a signed-in user reports a problem with screenshots; the admin is told by
email, marks it "working on it", then "resolved", which mails the user once. Only the author and the admins see it."""

from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient

from jobhunter import access
from jobhunter.accounts import reports, store, tokens

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64).decode()
ADMIN = "boss@example.com"


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    monkeypatch.setenv("ZONULY_SESSION_SECRET", "s" * 40)
    monkeypatch.setenv("ZONULY_ADMIN_EMAILS", ADMIN)
    monkeypatch.delenv("ZONULY_SMTP_HOST", raising=False)
    monkeypatch.setattr(access, "PUBLIC", True)
    monkeypatch.setattr(access, "AUTH_REQUIRED", True)
    monkeypatch.setattr(access, "_KEY", "")
    accounts = store.SqliteStore(tmp_path / "accounts.db")
    accounts.upsert_login("ann@example.com", provider="email")
    accounts.upsert_login(ADMIN, provider="google", name="The Boss")
    store.set_store(accounts)
    reports.set_store(reports.SqliteReports(tmp_path / "accounts.db", tmp_path / "reports"))
    reports._rate.clear()
    sent: list = []
    monkeypatch.setattr(reports, "_send", lambda to, parts, request, **kw: sent.append((to, parts[0], parts[1], kw)))
    yield sent
    store.set_store(None)
    reports.set_store(None)


def _client(email: str | None):
    from jobhunter.api import app

    c = TestClient(app)
    if email:
        c.cookies.set(access.SESSION_COOKIE, tokens.session_for({"id": 1, "email": email}))
    return c


def _report(c, **kw):
    body = {"kind": "problem", "message": "The Apply page shows no roles.", "page": "/apply",
            "images": [f"data:image/png;base64,{PNG}"]} | kw
    return c.post("/api/reports", json=body)


def test_a_report_needs_a_signed_in_user():
    assert _report(_client(None)).status_code == 401
    assert access.refusal("POST", "/api/reports", {})[0] == 401


def test_a_report_is_kept_with_its_screenshot_and_the_admin_is_mailed(_clean):
    ann = _client("ann@example.com")
    r = _report(ann, name="Ann Lee")
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["status"] == "new" and out["status_text"] == "Received" and out["images"] == 1
    assert r.headers["cache-control"] == "no-store"
    to, subject, text, kw = _clean[0]
    assert to == ADMIN and subject.startswith("[ZoNuLy] Problem #") and "Ann Lee <ann@example.com>" in text
    assert kw["reply_to"] == "ann@example.com"
    # the name asked once is kept on the profile
    assert store.get_store().get_user("ann@example.com")["name"] == "Ann Lee"
    img = ann.get(f"/api/reports/{out['id']}/images/0")
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert [x["id"] for x in ann.get("/api/reports/mine").json()["reports"]] == [out["id"]]


def test_only_the_author_and_an_admin_see_a_report():
    rid = _report(_client("ann@example.com")).json()["id"]
    bob = _client("bob@example.com")
    assert bob.get(f"/api/reports/{rid}/images/0").status_code == 404
    assert bob.get("/api/reports/mine").json()["reports"] == []
    assert bob.get("/api/reports/admin").status_code == 403
    boss = _client(ADMIN)
    assert boss.get(f"/api/reports/{rid}/images/0").status_code == 200
    listed = boss.get("/api/reports/admin").json()
    assert listed["counts"] == {"new": 1, "working": 0, "resolved": 0}
    assert listed["reports"][0]["email"] == "ann@example.com"


def test_working_then_resolved_mails_the_user_once(_clean):
    ann = _client("ann@example.com")
    rid = _report(ann).json()["id"]
    boss = _client(ADMIN)
    _clean.clear()
    w = boss.post(f"/api/reports/admin/{rid}/status", json={"status": "working"}).json()
    assert w["status_text"] == "We're working on it" and _clean == []
    assert ann.get("/api/reports/mine").json()["reports"][0]["status_text"] == "We're working on it"
    done = boss.post(f"/api/reports/admin/{rid}/status", json={"status": "resolved", "note": "Fixed the filter."})
    assert done.json()["emailed_at"] and done.json()["mail_error"] is None
    to, subject, text, _ = _clean[0]
    assert to == "ann@example.com" and subject == "Your ZoNuLy report has been resolved"
    assert "Thanks for telling us about this. The issue you reported has been resolved." in text
    assert "Fixed the filter." in text and "> The Apply page shows no roles." in text
    boss.post(f"/api/reports/admin/{rid}/status", json={"status": "resolved"})
    assert len(_clean) == 1                       # never mailed twice


def test_a_failed_resolved_mail_is_recorded_and_resolving_again_retries(monkeypatch, _clean):
    rid = _report(_client("ann@example.com")).json()["id"]
    boss = _client(ADMIN)

    def down(*a, **kw):
        raise OSError("smtp down")

    monkeypatch.setattr(reports, "_send", down)
    first = boss.post(f"/api/reports/admin/{rid}/status", json={"status": "resolved"}).json()
    assert first["status"] == "resolved" and "smtp down" in first["mail_error"] and not first["emailed_at"]
    monkeypatch.setattr(reports, "_send", lambda *a, **kw: None)
    again = boss.post(f"/api/reports/admin/{rid}/status", json={"status": "resolved"}).json()
    assert again["emailed_at"] and again["mail_error"] is None


def test_a_failed_admin_note_never_loses_the_report(monkeypatch):
    def down(*a, **kw):
        raise OSError("smtp down")

    monkeypatch.setattr(reports, "_send", down)
    r = _report(_client("ann@example.com"))
    assert r.status_code == 201
    assert len(_client(ADMIN).get("/api/reports/admin").json()["reports"]) == 1


@pytest.mark.parametrize("body, why", [
    ({"message": "x"}, "few words"),
    ({"kind": "rant"}, "Pick Problem"),
    ({"images": [PNG] * 4}, "At most 3"),
    ({"images": [base64.b64encode(b"%PDF-1.7 not an image").decode()]}, "PNG, JPEG"),
    ({"images": [base64.b64encode(b"\xff\xd8\xff" + b"0" * 1_600_000).decode()]}, "too large"),
    ({"message": "y" * 2001}, "under 2000"),
])
def test_what_is_refused(body, why):
    r = _report(_client("ann@example.com"), **body)
    assert r.status_code == 422 and why in r.json()["detail"]


def test_five_an_hour_per_account():
    ann = _client("ann@example.com")
    assert all(_report(ann).status_code == 201 for _ in range(5))
    assert _report(ann).status_code == 422


def test_the_profile_shows_and_sets_the_name_and_me_says_who_is_admin():
    ann = _client("ann@example.com")
    assert ann.get("/api/auth/profile").json()["provider"] == "email"
    assert ann.patch("/api/auth/profile", json={"name": "  Ann   Lee "}).json()["name"] == "Ann Lee"
    assert ann.get("/api/auth/me").json()["user"]["admin"] is False
    assert _client(ADMIN).get("/api/auth/me").json()["user"]["admin"] is True
    assert _client(None).get("/api/auth/profile").status_code == 401


def test_reports_are_never_cached():
    from jobhunter import snapshot_cache

    assert "/api/reports" in snapshot_cache._SKIP


def test_the_catalyst_store_makes_the_documented_calls(monkeypatch):
    calls: list = []

    class Resp:
        content = b"\x89PNG..."

    def call(self, request, method, path, *, accept="", raw=False, **kw):
        calls.append((method, path, kw))
        if path == "/folder":
            return {"data": [{"id": 11, "folder_name": "Other"}, {"id": 42, "folder_name": "ZonulyReports"}]}
        if path.endswith("/file") and method == "POST":
            return {"data": {"id": 9001, "file_name": kw["data"]["file_name"]}}
        if raw:
            return Resp()
        if path.endswith("/row") and method == "POST":
            return {"data": [{"ROWID": "555"}]}
        if path == "/query":
            return {"data": [{"ZonulyReports": {"ROWID": "555", "user_email": "ann@example.com", "status": "working",
                                                "data": '{"kind": "problem", "message": "m", "files": []}',
                                                "CREATEDTIME": "2026-12-12 10:00:00"}}]}
        return {"data": []}

    monkeypatch.setattr(store.CatalystStore, "_call", call)
    c = reports.CatalystReports()
    fid = c.put_image(b"\x89PNG", "image/png", request=object())
    assert fid == "9001" and calls[1][:2] == ("POST", "/folder/42/file")
    assert set(calls[1][2]["files"]["code"][1:]) == {b"\x89PNG", "image/png"}
    assert c.read_image("9001", request=object()) == b"\x89PNG..."
    assert calls[-1][1] == "/folder/42/file/9001/download"
    assert c.insert({"email": "ann@example.com", "status": "new", "kind": "problem"}, request=object()) == "555"
    row = calls[-1][2]["json"][0]
    assert row["user_email"] == "ann@example.com" and row["status"] == "new" and '"kind": "problem"' in row["data"]
    got = c.get("555", request=object())
    assert got["id"] == "555" and got["status"] == "working" and got["created_at"] == "2026-12-12 10:00:00"
    assert "WHERE ROWID = 555" in calls[-1][2]["json"]["query"]
    c.list("o'neil@example.com", request=object())
    assert "user_email = 'o''neil@example.com'" in calls[-1][2]["json"]["query"]
    assert c.get("1 OR 1=1", request=object()) is None


def test_a_returning_user_stays_signed_in_their_session_is_renewed():
    from jobhunter.api import app

    fresh = TestClient(app)
    fresh.cookies.set(access.SESSION_COOKIE, tokens.session_for({"id": 1, "email": "ann@example.com"}))
    r = fresh.get("/api/auth/me")
    assert r.json()["user"]["email"] == "ann@example.com" and "set-cookie" not in r.headers   # not yet a day old

    old = TestClient(app)
    old.cookies.set(access.SESSION_COOKIE,
                    tokens.sign("session", {"uid": "1", "email": "ann@example.com"}, tokens.SESSION_TTL - 3 * 86400))
    r = old.get("/api/auth/me")
    assert r.json()["user"]["email"] == "ann@example.com"
    renewed = tokens.read_session(r.cookies.get(access.SESSION_COOKIE))
    assert renewed["email"] == "ann@example.com" and renewed["exp"] > tokens.read_session(
        tokens.sign("session", {}, tokens.SESSION_TTL - 60))["exp"]
    assert "httponly" in r.headers["set-cookie"].lower() and r.headers["cache-control"] == "no-store"
    # the same session sends a report with no new sign-in
    assert _report(old).status_code == 201


def test_a_profile_picture_is_stored_and_shown_only_to_its_owner():
    ann = _client("ann@example.com")
    assert ann.get("/api/auth/avatar").status_code == 404                     # none yet: the page shows the initial
    r = ann.put("/api/auth/avatar", json={"image": f"data:image/png;base64,{PNG}"})
    assert r.status_code == 200 and r.json()["avatar"]
    got = ann.get("/api/auth/avatar")
    assert got.status_code == 200 and got.headers["content-type"] == "image/png"
    assert ann.get("/api/auth/profile").json()["avatar"] == r.json()["avatar"]
    assert _client("bob@example.com").get("/api/auth/avatar").status_code == 404
    assert _client(None).put("/api/auth/avatar", json={"image": PNG}).status_code == 401
    bad = ann.put("/api/auth/avatar", json={"image": base64.b64encode(b"<svg onload=x>").decode()})
    assert bad.status_code == 422


def test_without_the_table_a_report_still_reaches_the_admin_by_email_with_its_screenshots(monkeypatch, _clean):
    class NoTable(reports.SqliteReports):
        def insert(self, rec, request=None):
            raise store.StoreError("Data Store POST /table/ZonulyReports/row -> HTTP 404: No such resource")

    st = reports.get_store()
    reports.set_store(NoTable(st.path, st.files))
    r = _report(_client("ann@example.com"))
    assert r.status_code == 201 and r.json()["saved"] is False and r.json()["status_text"] == "Received"
    to, subject, text, kw = _clean[0]
    assert to == ADMIN and "(by email, not saved)" in subject and "ZonulyReports table" in text
    assert kw["attachments"][0][1] == "image/png" and kw["attachments"][0][2] == "screenshot-1.png"
    assert kw["reply_to"] == "ann@example.com"


def test_a_user_never_sees_the_stores_own_error(monkeypatch):
    class Down(reports.SqliteReports):
        def insert(self, rec, request=None):
            raise store.StoreError("Data Store POST /table/ZonulyReports/row -> HTTP 404: INVALID_ID")

    st = reports.get_store()
    reports.set_store(Down(st.path, st.files))
    monkeypatch.setattr(reports, "_send", lambda *a, **kw: (_ for _ in ()).throw(OSError("smtp down")))
    r = _report(_client("ann@example.com"))
    assert r.status_code == 503
    assert r.json()["detail"] == "Sorry, we couldn't send your report just now. Please try again in a minute."
    assert "Data Store" not in r.text and "404" not in r.text


def test_screenshots_always_ride_on_the_admin_email_and_a_refused_upload_keeps_the_report(_clean):
    r = _report(_client("ann@example.com"))
    assert r.status_code == 201 and _clean[0][3]["attachments"][0][2] == "screenshot-1.png"

    class FileStoreGone(reports.SqliteReports):
        def put_image(self, data, mime, request=None):
            raise store.StoreError("File Store POST /folder/1/file -> HTTP 410: deprecated")

    st = reports.get_store()
    reports.set_store(FileStoreGone(st.path, st.files))
    _clean.clear()
    r = _report(_client("ann@example.com"))
    assert r.status_code == 201 and r.json().get("saved") is not False and r.json()["images"] == 0
    assert _clean[0][3]["attachments"][0][1] == "image/png" and "Screenshots (attached): 1" in _clean[0][2]
    listed = _client(ADMIN).get("/api/reports/admin").json()["reports"][0]
    assert listed["screenshots_emailed"] == 1 and listed["images"] == 0
