"""SEC Form D — US startups that just raised, read from EDGAR (master brief P3, 2026-12-06).

A Form D is filed within 15 days of a private raise. It names the issuer, its industry group, the amount
sold and the date of first sale: a funding event days before the press has it, for free.

* Search: ``GET efts.sec.gov/LATEST/search-index?forms=D&dateRange=custom&startdt=..&enddt=..&from=N``
  (EDGAR full-text search; 100 hits a page; each hit's ``_source`` has ``adsh``, ``ciks``, ``display_names``,
  ``biz_states``, ``file_date``). Shape checked live on 2026-12-06: 533 Form D filings for 3-4 Dec.
* Filing: ``GET www.sec.gov/Archives/edgar/data/<cik>/<adsh without dashes>/primary_doc.xml`` —
  ``issuerName``, ``industryGroupType``, ``totalAmountSold``, ``dateOfFirstSale/value``, ``isAmendment``.

SEC's fair-access rules ask every client to name itself with a contact email in the User-Agent and to stay
under 10 requests a second; this reads at most 4 a second and **refuses to run without a User-Agent that
carries an email** (``sources.sec_formd.user_agent``, Tejmul fills it in). Only technology industry groups,
only new filings (no amendments), only issuers that are companies (no pooled funds).
"""

from __future__ import annotations

import asyncio
import logging
import re
import xml.etree.ElementTree as ET
from datetime import date, timedelta

import httpx

from jobhunter import CONFIG

log = logging.getLogger(__name__)

_OPTS = (CONFIG.get("sources") or {}).get("sec_formd") or {}
SEARCH = "https://efts.sec.gov/LATEST/search-index"
DOC = "https://www.sec.gov/Archives/edgar/data/{cik}/{adsh}/primary_doc.xml"
TECH = {s.lower() for s in (_OPTS.get("industries") or ["Computers", "Other Technology", "Telecommunications"])}
MIN_USD_M = float(_OPTS.get("min_usd_m", 0.5))
MAX_FILINGS = int(_OPTS.get("max_filings", 600))
GAP_S = 0.25                                   # ≤ 4 requests a second (SEC allows 10)
_US = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY "
          "NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR".split())


def user_agent() -> str | None:
    """The configured User-Agent, or None when it carries no contact email (then the job does not run)."""
    ua = str(_OPTS.get("user_agent") or "").strip()
    return ua if re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", ua) else None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _first(root: ET.Element, name: str) -> str | None:
    for el in root.iter():
        if _local(el.tag) == name:
            text = (el.text or "").strip()
            if text:
                return text
            for child in el:                      # <dateOfFirstSale><value>2026-11-19</value></dateOfFirstSale>
                if _local(child.tag) == "value" and (child.text or "").strip():
                    return child.text.strip()
    return None


def parse_doc(xml: str) -> dict | None:
    """One primary_doc.xml → {name, industry, amount_usd_m, first_sale, state, amendment}, or None."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None
    name = _first(root, "entityName") or _first(root, "issuerName")
    if not name:
        return None
    sold = _first(root, "totalAmountSold")
    try:
        amount = round(float(sold) / 1e6, 3) if sold and sold.replace(".", "", 1).isdigit() else None
    except ValueError:
        amount = None
    return {"name": re.sub(r"\s+", " ", name).strip(), "industry": _first(root, "industryGroupType"),
            "fund_type": _first(root, "investmentFundType"), "amount_usd_m": amount,
            "first_sale": _first(root, "dateOfFirstSale"), "state": _first(root, "stateOrCountry"),
            "amendment": (_first(root, "isAmendment") or "").lower() == "true"}


def keep(doc: dict) -> bool:
    """A new (not amended) technology raise by a company, at or above the floor."""
    if not doc or doc.get("amendment") or doc.get("fund_type"):
        return False
    if str(doc.get("industry") or "").lower() not in TECH:
        return False
    return doc.get("amount_usd_m") is None or doc["amount_usd_m"] >= MIN_USD_M


def hits(data: dict) -> list[dict]:
    """Search JSON → [{adsh, cik, file_date, name}] (one per filing)."""
    out = []
    for h in ((data or {}).get("hits") or {}).get("hits") or []:
        s = h.get("_source") or {}
        if s.get("form") != "D" or not s.get("adsh") or not s.get("ciks"):
            continue
        out.append({"adsh": s["adsh"], "cik": str(int(s["ciks"][0])), "file_date": s.get("file_date"),
                    "name": re.sub(r"\s*\(CIK \d+\)\s*$", "", (s.get("display_names") or [""])[0]).strip()})
    return out


async def fetch(days: int = 1, *, today: date | None = None) -> list[dict]:
    """Form D filings of the last `days` days that are technology raises. Network call (EDGAR)."""
    ua = user_agent()
    if not ua:
        raise RuntimeError("sec_formd: sources.sec_formd.user_agent needs a contact email (SEC fair access)")
    end = today or date.today()
    start = end - timedelta(days=days)
    out: list[dict] = []
    async with httpx.AsyncClient(headers={"User-Agent": ua, "Accept-Encoding": "gzip"}, timeout=30) as http:
        filings: list[dict] = []
        frm = 0
        while len(filings) < MAX_FILINGS:
            r = await http.get(SEARCH, params={"forms": "D", "dateRange": "custom", "startdt": start.isoformat(),
                                               "enddt": end.isoformat(), "from": frm})
            r.raise_for_status()
            page = hits(r.json())
            filings.extend(page)
            await asyncio.sleep(GAP_S)
            if len(page) < 100:
                break
            frm += 100
        for f in filings[:MAX_FILINGS]:
            r = await http.get(DOC.format(cik=f["cik"], adsh=f["adsh"].replace("-", "")))
            await asyncio.sleep(GAP_S)
            if r.status_code != 200:
                continue
            doc = parse_doc(r.text)
            if keep(doc):
                region = "us" if (doc.get("state") or "").upper() in _US else None
                out.append({**doc, "region": region, "file_date": f["file_date"], "adsh": f["adsh"],
                            "url": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={f['cik']}"})
    log.info("sec_formd: %d filings read, %d technology raises", len(filings), len(out))
    return out
