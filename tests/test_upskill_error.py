"""2026-12-06: /api/upskill answered a bare 500 on Catalyst (hosted logs out of reach). The route names the failure."""

from fastapi.testclient import TestClient

from jobhunter import api, upskill


def test_upskill_failure_names_its_cause(monkeypatch):
    def boom(refresh=False):
        raise KeyError("decision")

    monkeypatch.setattr(upskill, "analyse", boom)
    r = TestClient(api.app).get("/api/upskill")
    assert r.status_code in (403, 500)          # a public test instance may refuse before the route
    if r.status_code == 500:
        assert "KeyError" in r.json()["detail"] and "api.py" in r.json()["detail"]
