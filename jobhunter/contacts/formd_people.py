"""Executive officers on the company's latest SEC Form D (P10.4 source 9, 2026-12-07) — US founders and executives.

EDGAR full-text search for a Form D by the company's exact name, then that filing's ``primary_doc.xml``
``relatedPersonsList``: the people the company itself names as its executive officers (directors and promoters,
often investors, are left out). Evidence ``formd`` (0.7), 540 days from the filing.

SEC fair access: a User-Agent with a monitored contact address, at most 4 requests a second. It is
``sources.sec_formd.user_agent`` — empty today, so this source reports "skipped" until Tejmul fills it in.
"""

from __future__ import annotations

import time
import xml.etree.ElementTree as ET

import httpx

from jobhunter.contacts import github_miner as gm
from jobhunter.contacts.people_store import Found, Signal, save
from jobhunter.db import Company, get_session, init_db
from jobhunter.scrapers import sec_formd

KEEP = {"executive officer"}


def related_people(xml: str) -> list[dict]:
    """[{name, roles}] from one primary_doc.xml (pure)."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return []
    out = []
    for el in root.iter():
        if sec_formd._local(el.tag) != "relatedPersonInfo":
            continue
        parts, roles = {}, []
        for sub in el.iter():
            tag = sec_formd._local(sub.tag)
            if tag in ("firstName", "middleName", "lastName") and (sub.text or "").strip():
                parts[tag] = sub.text.strip()
            elif tag == "relationship" and (sub.text or "").strip():
                roles.append(sub.text.strip())
        name = " ".join(parts[k] for k in ("firstName", "middleName", "lastName") if k in parts)
        if name and parts.get("lastName"):
            out.append({"name": name.title() if name.isupper() else name, "roles": roles})
    return out


def find(company_id: int) -> dict:
    init_db()
    ua = sec_formd.user_agent()
    with get_session() as s:
        c = s.get(Company, company_id)
        if c is None:
            return {"error": f"no company {company_id}"}
        name = c.name
    if not ua:
        return {"company": name, "kind": "formd", "calls": 0,
                "skipped": "sources.sec_formd.user_agent needs a contact address (SEC fair access)"}
    want = gm._norm(name)
    with httpx.Client(headers={"User-Agent": ua, "Accept-Encoding": "gzip"}, timeout=30) as http:
        r = http.get(sec_formd.SEARCH, params={"q": f'"{name}"', "forms": "D"})
        time.sleep(sec_formd.GAP_S)
        filings = [f for f in sec_formd.hits(r.json() if r.status_code == 200 else {}) if gm._norm(f["name"]) == want]
        if not filings:
            return {"company": name, "kind": "formd", "found": 0, "calls": 1}
        f = max(filings, key=lambda x: x.get("file_date") or "")
        doc = http.get(sec_formd.DOC.format(cik=f["cik"], adsh=f["adsh"].replace("-", "")))
    url = f"https://www.sec.gov/Archives/edgar/data/{f['cik']}/{f['adsh'].replace('-', '')}/"
    found = []
    for p in related_people(doc.text if doc.status_code == 200 else ""):
        roles = [r for r in p["roles"] if r.lower() in KEEP]
        if not roles:
            continue
        found.append(Found(
            name=p["name"], source="formd", channel="sec", url=url, role=", ".join(p["roles"]), name_source="sec",
            public_mention=f"{p['name']}, {', '.join(p['roles'])} of {name} on its SEC Form D filed {f['file_date']}",
            signals=[Signal("formd", "public_record", url, f"{', '.join(p['roles'])} on Form D {f['adsh']}")]))
    res = save(company_id, found) if found else {"added": 0, "refreshed": 0}
    return {"company": name, "kind": "formd", "filing": f["adsh"], "found": len(found), "calls": 2, **res}


__all__ = ["find", "related_people"]
