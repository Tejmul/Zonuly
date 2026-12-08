"""Public lists of employers that sponsor work visas, so a role abroad is judged by its company (2026-12-09, his ask:
"add netherlands and canada too and its not like somethign i have to specify country see company and add thats it").

Each list is the government's own, free, no sign-in:

  uk  Home Office register of licensed sponsors: workers (gov.uk CSV, updated every working day) — the
      Skilled Worker and Scale-up routes
  nl  IND public register of recognised sponsors, regular labour and highly skilled migrants (an HTML table)
  ca  ESDC: employers issued a positive LMIA (open.canada.ca, quarterly XLSX) — the last four quarters, and
      only software / IT occupations (NOC 2121x–2123x, 21311, 2222x)
  us  USCIS H-1B employer data hub (CSV per fiscal year; the newest published) — employers with initial approvals

`refresh()` (schedule job visa.registers, weekly) downloads each into data/visa_registers/<country>.json.gz;
`lookup(company, country)` says whether a company is on its country's list, with the name it is listed under.
A name matches when it is the same after legal suffixes (Ltd, B.V., Inc, GmbH …) and generic tails ("Technologies",
"Labs", "UK") are taken off: "Wayve" = "Wayve Technologies Ltd". The listed name, town and source go on the card,
so a same-name mismatch is visible. No list is ever guessed or filled in: a country whose file is missing has no
register route.

Layering: validation level (httpx, files under data/); used by visa_route.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import logging
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from jobhunter import CONFIG, ROOT

log = logging.getLogger(__name__)

_C = (CONFIG.get("visa_route") or {}).get("registers") or {}
DIR = ROOT / str(_C.get("dir", "data/visa_registers"))
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")
CA_QUARTERS = int(_C.get("ca_quarters", 4))

UK_PAGE = "https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers"
NL_PAGE = ("https://ind.nl/en/public-register-recognised-sponsors/"
           "public-register-regular-labour-and-highly-skilled-migrants")
CA_API = "https://open.canada.ca/data/api/action/package_show?id=90fed587-1364-4f33-a9ee-208181dc0b97"
US_PAGE = "https://www.uscis.gov/tools/reports-and-studies/h-1b-employer-data-hub/h-1b-employer-data-hub-files"

LABEL = {"uk": "UK register of licensed sponsors", "nl": "IND register of recognised sponsors",
         "ca": "Canada positive-LMIA employers (software / IT)", "us": "USCIS H-1B employer data hub"}
#: visa_route's country names → register keys
COUNTRY_KEY = {"uk": "uk", "netherlands": "nl", "canada": "ca", "us": "us"}

_UK_ROUTES = re.compile(r"skilled worker|scale-up", re.I)
_CA_TECH = re.compile(r"^(?:212[123]\d|2121\d|21311|2222\d)-")


# ------------------------------------------------------------------ names

_LEGAL = {"ltd", "limited", "llc", "inc", "incorporated", "corp", "corporation", "co", "company", "gmbh", "bv", "nv",
          "sa", "sas", "sarl", "plc", "lp", "llp", "pty", "ag", "ab", "oy", "as", "aps", "spa", "srl", "ulc", "ltee",
          "se", "kg", "ug", "sec", "pc", "pllc", "lc", "the"}
_GENERIC = {"technologies", "technology", "tech", "labs", "lab", "software", "systems", "group", "holdings", "holding",
            "international", "global", "solutions", "services", "digital", "ai", "io", "hq", "uk", "europe", "eu",
            "nl", "netherlands", "nederland", "canada", "usa", "us", "america", "operations", "development", "it",
            "and", "of", "branch", "dutch", "london", "inc", "bank"}
#: words of a location that name no town: what is left of "Remote (USA)" or "United Kingdom" once they are gone is empty
_PLACELESS = {"remote", "usa", "us", "u", "s", "united", "states", "kingdom", "uk", "only", "hybrid", "canada",
              "netherlands", "nederland", "office", "or", "within", "the", "anywhere", "in", "and", "based", "of",
              "america", "england", "britain", "great", "country", "nationwide", "wide", "multiple", "locations"}
_TA = re.compile(r"\s+(?:t/a|ta|trading as|d/b/a|dba|o/a|operating as)\s+", re.I)


def _tokens(name: str) -> list[str]:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b([a-z])\.\s?([a-z])\.(?:\s?([a-z])\.)?", lambda m: "".join(g for g in m.groups() if g), s)
    s = s.replace("&", " and ").replace("+", " and ")
    return re.sub(r"[^a-z0-9]+", " ", s).split()


def key(name: str | None, *, generic: bool = True) -> str:
    """The comparable form: no accents, punctuation or legal suffixes, and (generic=True) no generic tails either.
    "" when nothing is left."""
    t = _tokens(name or "")
    while t and t[0] == "the":
        t.pop(0)
    drop = _LEGAL | _GENERIC if generic else _LEGAL
    while t and t[-1] in drop and len(t) > 1:
        t.pop()
    if t and t[-1] in _LEGAL:
        t.pop()
    return " ".join(t)


def _listed(raw: str) -> str:
    """The registered name only: a trading name ("Crouch End Cafe Ltd T/A BEAM") is not matched — it made a café
    of an AI start-up called Beam (2026-12-09)."""
    return _TA.split(raw or "")[0]


# ------------------------------------------------------------------ fetching

def _get(http, url: str, **kw):
    r = http.get(url, headers={"User-Agent": UA}, follow_redirects=True, timeout=120, **kw)
    r.raise_for_status()
    return r


def fetch_uk(http) -> tuple[str, list[list[str]]]:
    page = _get(http, UK_PAGE).text
    m = re.search(r'https://assets\.publishing\.service\.gov\.uk/[^"\']+\.csv', page)
    if not m:
        raise ValueError("no CSV link on the gov.uk page")
    rows = []
    for r in csv.DictReader(io.StringIO(_get(http, m.group(0)).content.decode("utf-8-sig", "replace"))):
        if _UK_ROUTES.search(r.get("Route") or ""):
            rows.append([(r.get("Organisation Name") or "").strip(), (r.get("Town/City") or "").strip(" ,"),
                         (r.get("Route") or "").strip()])
    return m.group(0), rows


def fetch_nl(http) -> tuple[str, list[list[str]]]:
    page = _get(http, NL_PAGE).text
    rows = [[re.sub(r"\s+", " ", _unescape(n)).strip(), "", f"KvK {kvk.strip()}"]
            for n, kvk in re.findall(r'<th scope="row">(.*?)</th>\s*<td>(.*?)</td>', page, re.S)]
    if len(rows) < 1000:
        raise ValueError(f"only {len(rows)} rows read from the IND register")
    return NL_PAGE, rows


def _unescape(s: str) -> str:
    import html
    return html.unescape(re.sub(r"<[^>]+>", "", s))


def _xlsx_rows(data: bytes):
    """The first sheet of an .xlsx as lists of strings (no openpyxl on this machine)."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    z = zipfile.ZipFile(io.BytesIO(data))
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        shared = ["".join(t.text or "" for t in si.iter(ns + "t"))
                  for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(ns + "si")]
    sheet = next(n for n in z.namelist() if n.startswith("xl/worksheets/sheet"))
    for row in ET.fromstring(z.read(sheet)).iter(ns + "row"):
        out = []
        for c in row.findall(ns + "c"):
            v = c.find(ns + "v")
            if v is not None:
                out.append(shared[int(v.text)] if c.get("t") == "s" else (v.text or ""))
            else:
                out.append("".join(t.text or "" for t in c.iter(ns + "t")))
        yield [x.strip() for x in out]


def fetch_ca(http) -> tuple[str, list[list[str]]]:
    res = _get(http, CA_API).json()["result"]["resources"]
    xlsx = sorted((r for r in res if (r.get("format") or "").upper() == "XLSX" and "_pos_en" in (r.get("url") or "")),
                  key=lambda r: r.get("url"))[-CA_QUARTERS:]
    if not xlsx:
        raise ValueError("no English positive-LMIA XLSX on open.canada.ca")
    rows = []
    for r in xlsx:
        quarter = re.search(r"(\d{4}q\d)", r["url"])
        head = None
        for vals in _xlsx_rows(_get(http, r["url"]).content):
            if head is None:
                if "Employer" in vals and "Occupation" in vals:
                    head = {h: i for i, h in enumerate(vals)}
                continue
            get = lambda h: vals[head[h]] if head[h] < len(vals) else ""  # noqa: E731
            if _CA_TECH.match(get("Occupation")):
                rows.append([get("Employer"), get("Address").split(",")[0].strip(),
                             f"{get('Occupation')[:60]} ({quarter.group(1).upper() if quarter else '?'})"])
    return CA_API, rows


def fetch_us(http) -> tuple[str, list[list[str]]]:
    page = _get(http, US_PAGE).text
    links = sorted(set(re.findall(r'href="([^"]*h1b_datahubexport-(\d{4})\.csv)"', page)), key=lambda x: x[1])
    if not links:
        raise ValueError("no H-1B data hub CSV link")
    path, year = links[-1]
    url = path if path.startswith("http") else "https://www.uscis.gov" + path
    rows = []
    for r in csv.DictReader(io.StringIO(_get(http, url).content.decode("utf-8-sig", "replace"))):
        try:
            approved = int((r.get("Initial Approval") or "0").replace(",", ""))
        except ValueError:
            approved = 0
        if approved > 0 and (r.get("Employer") or "").strip():
            rows.append([r["Employer"].strip(), (r.get("City") or "").strip().title(),
                         f"FY{year}: {approved} initial H-1B approval{'s' if approved > 1 else ''}"])
    return url, rows


FETCH = {"uk": fetch_uk, "nl": fetch_nl, "ca": fetch_ca, "us": fetch_us}


def path_of(country: str) -> Path:
    return DIR / f"{country}.json.gz"


def refresh(countries: tuple[str, ...] | None = None) -> dict:
    """Download every list again. A list that fails keeps its last good file."""
    import httpx

    DIR.mkdir(parents=True, exist_ok=True)
    out: dict = {"fetched": 0, "lists": {}, "errors": {}}
    with httpx.Client() as http:
        for c in countries or tuple(FETCH):
            try:
                source, rows = FETCH[c](http)
            except Exception as e:  # noqa: BLE001 — one list failing must not stop the others
                out["errors"][c] = f"{type(e).__name__}: {e}"[:200]
                log.warning("visa register %s not refreshed: %s", c, e)
                continue
            data = {"country": c, "label": LABEL[c], "source": source, "rows": rows,
                    "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            tmp = path_of(c).with_suffix(".tmp")
            with gzip.open(tmp, "wt", encoding="utf-8") as f:
                json.dump(data, f)
            tmp.replace(path_of(c))
            out["lists"][c] = len(rows)
            out["fetched"] += len(rows)
    _index.cache_clear()
    if not out["errors"]:
        out.pop("errors")
    return out


# ------------------------------------------------------------------ looking up

@dataclass(frozen=True)
class Hit:
    country: str      # uk | nl | ca | us
    name: str         # the name it is listed under
    town: str
    note: str         # route, KvK number, occupation and quarter, approvals
    label: str        # which list
    source: str       # the URL it was read from
    fetched_at: str


@lru_cache(maxsize=8)
def _index(country: str, mtime: float) -> tuple[dict[str, list[list[str]]], dict]:
    p = path_of(country)
    with gzip.open(p, "rt", encoding="utf-8") as f:
        data = json.load(f)
    idx: dict[str, list[tuple[list[str], bool]]] = {}
    for row in data.get("rows") or []:
        name = _listed(row[0])
        k = key(name)
        if k:
            idx.setdefault(k, []).append((row, key(name, generic=False) == k))
    return idx, {k: data.get(k) for k in ("label", "source", "fetched_at")}


def lookup(company: str | None, country: str | None, location: str | None = None) -> Hit | None:
    """The company's row on its country's list, or None (not listed, no list for that country, no file yet).

    Strong: the listed name is the company's own plus only a legal suffix ("iwoca Limited"), or the company's name
    has two words or more ("Oodle Finance"). A one-word name that matches only once a generic word is dropped
    ("Faculty" ~ "Faculty Services Limited", Edinburgh) counts only when the listed town is in the role's location,
    or the location names no town ("Remote (USA)": "SITECORE USA INC") — the Dutch list names no town, so there it
    counts as it is. Of several rows, the one in the role's town first."""
    c = COUNTRY_KEY.get(country or "")
    k = key(company)
    if not c or len(k) < 3:                        # "AI", "X": too short to say which company it is
        return None
    p = path_of(c)
    if not p.exists():
        return None
    idx, meta = _index(c, p.stat().st_mtime)
    loc = (location or "").lower()
    in_town = lambda r: bool(r[1]) and r[1].lower() in loc  # noqa: E731
    town_named = bool(set(_tokens(loc)) - _PLACELESS)       # "London" names one; "Remote (USA)", "US Only" do not
    rows = [r for r, exact in idx.get(k) or []
            if exact or " " in k or c == "nl" or in_town(r) or not town_named]
    if not rows:
        return None
    row = next((r for r in rows if in_town(r)), rows[0])
    return Hit(c, row[0], row[1], row[2], meta.get("label") or LABEL[c], meta.get("source") or "",
               meta.get("fetched_at") or "")


__all__ = ["COUNTRY_KEY", "DIR", "FETCH", "Hit", "LABEL", "key", "lookup", "path_of", "refresh"]
