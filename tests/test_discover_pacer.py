"""2026-12-10: Workable's widget API refused 1,170 of ~1,200 burst probes in one index.names run (HTTP 429), so 390 of
400 companies counted as errors. Its probes now go one at a time; after RATE_LIMIT_TRIP refusals in a row the run
skips it, and a skip is not an error."""

from __future__ import annotations

import asyncio
import time

import httpx

from jobhunter.scrapers import discover


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_paced_probes_go_one_at_a_time():
    workable: list[float] = []

    def handler(req):
        if "workable" in req.url.host:
            workable.append(time.monotonic())
        return httpx.Response(404)

    async def go():
        pacer = discover.Pacer({"workable": 0.05})
        async with _client(handler) as http:
            await asyncio.gather(*(discover.find_ats_wide(http, f"Acme {i}", pacer=pacer) for i in range(4)))

    asyncio.run(go())
    assert len(workable) == 4                                       # one slug per company, not three
    assert all(b - a >= 0.045 for a, b in zip(workable, workable[1:]))


def test_a_burst_of_refusals_trips_and_the_rest_are_skipped_not_errors():
    workable_calls = []

    def handler(req):
        if "workable" in req.url.host:
            workable_calls.append(str(req.url))
            return httpx.Response(429)
        return httpx.Response(404)

    async def go():
        pacer = discover.Pacer({"workable": 0.0}, trip=3)
        async with _client(handler) as http:
            res = [await discover.find_ats_wide(http, f"Company{i}", pacer=pacer) for i in range(6)]
        return pacer, res

    pacer, res = asyncio.run(go())
    assert len(workable_calls) == 3 and pacer.off == {"workable"}
    assert pacer.report() == {"refused": {"workable": 3}, "skipped": {"workable": 3}, "off": ["workable"]}
    assert [errors for _hit, errors in res] == [1, 1, 1, 0, 0, 0]     # skips are not errors


def test_a_paced_board_is_still_found():
    def handler(req):
        if "workable" in req.url.host and req.url.path.endswith("/acme"):
            return httpx.Response(200, json={"jobs": [{"title": "SWE"}]})
        return httpx.Response(404)

    async def go():
        async with _client(handler) as http:
            return await discover.find_ats_wide(http, "Acme", pacer=discover.Pacer({"workable": 0.0}))

    hit, errors = asyncio.run(go())
    assert hit == ("workable", "acme", 1) and errors == 0
