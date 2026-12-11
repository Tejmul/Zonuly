"""/api/reports/* — the problem box (2026-12-12, jobhunter/accounts/reports.py).

  POST /api/reports                         a signed-in user sends a report (kind, message, page, screenshots)
  GET  /api/reports/mine                    their reports and where each stands
  GET  /api/reports/{id}/images/{n}         a screenshot, for its author or an admin
  GET  /api/reports/admin?status=           every report (admins)
  POST /api/reports/admin/{id}/status       new | working | resolved, with an optional note (admins)

Every answer is per person: never cached (snapshot_cache skips /api/reports; Cache-Control no-store here).
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from jobhunter.accounts import reports
from jobhunter.accounts.store import StoreError

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/reports", tags=["reports"])

#: 3 screenshots of at most 1.5 MB, base64, plus the text
MAX_BODY = 7_000_000
_NO_STORE = {"Cache-Control": "no-store"}


def _user(request: Request) -> dict:
    u = reports.viewer(request.headers)
    if u is None:
        raise HTTPException(401, "Sign in to send a report.")
    return u


def _admin(request: Request) -> dict:
    u = _user(request)
    if not reports.is_admin(u):
        raise HTTPException(403, "Only the ZoNuLy team can open this.")
    return u


def _unavailable(e: Exception):
    # the cause goes to the log, never to the user (2026-12-12: a user was shown Catalyst's raw 404)
    log.warning("reports unavailable: %s", e)
    return HTTPException(503, "Sorry, we couldn't send your report just now. Please try again in a minute.")


@router.post("")
async def send(request: Request):
    user = _user(request)
    if int(request.headers.get("content-length") or 0) > MAX_BODY:
        raise HTTPException(413, "The screenshots are too large together; send fewer or smaller ones.")
    try:
        body = await request.json()
    except ValueError as e:
        raise HTTPException(400, "The report could not be read.") from e
    if not isinstance(body, dict):
        raise HTTPException(400, "The report could not be read.")
    try:
        out = reports.create(user, body, request=request, user_agent=request.headers.get("user-agent"))
    except reports.ReportError as e:
        raise HTTPException(422, str(e)) from e
    except StoreError as e:
        raise _unavailable(e) from e
    return JSONResponse(out, status_code=201, headers=_NO_STORE)


@router.get("/mine")
def mine(request: Request):
    user = _user(request)
    try:
        return JSONResponse({"reports": reports.mine(user, request=request)}, headers=_NO_STORE)
    except StoreError as e:
        raise _unavailable(e) from e


@router.get("/admin")
def admin_list(request: Request, status: str | None = None):
    _admin(request)
    try:
        return JSONResponse(reports.everything(request=request, status=status), headers=_NO_STORE)
    except StoreError as e:
        raise _unavailable(e) from e


@router.post("/admin/{rid}/status")
async def admin_status(rid: str, request: Request):
    _admin(request)
    try:
        body = await request.json()
    except ValueError as e:
        raise HTTPException(400, "Could not read the change.") from e
    try:
        out = reports.set_status(rid, str((body or {}).get("status") or ""), (body or {}).get("note"), request=request)
    except reports.ReportError as e:
        raise HTTPException(422, str(e)) from e
    except StoreError as e:
        raise _unavailable(e) from e
    if out is None:
        raise HTTPException(404, "No such report.")
    return JSONResponse(out, headers=_NO_STORE)


@router.get("/{rid}/images/{n}")
def screenshot(rid: str, n: int, request: Request):
    user = _user(request)
    try:
        got = reports.image(rid, n, user, request=request)
    except StoreError as e:
        raise _unavailable(e) from e
    if got is None:
        raise HTTPException(404, "No such screenshot.")
    data, mime = got
    return Response(data, media_type=mime, headers={"Cache-Control": "private, max-age=3600",
                                                    "X-Content-Type-Options": "nosniff"})
