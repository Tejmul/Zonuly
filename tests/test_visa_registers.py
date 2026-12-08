"""2026-12-09: a role abroad is judged by its company — is it on its country's public list of visa sponsors
(jobhunter/visa_registers.py)? His ask: "its not like somethign i have to specify country see company and add thats it"."""

from __future__ import annotations

import gzip
import io
import json
import zipfile

import pytest
from sqlmodel import Session

from jobhunter import today10
from jobhunter import visa_registers as regs
from jobhunter import visa_route as vr
from tests.test_p6_today10 import NOW, _company, _job, eng  # noqa: F401 — the fixture

EN = "We hire new graduates to build our Python and TypeScript platform. English is our working language."


def _write(tmp_path, country, rows):
    with gzip.open(tmp_path / f"{country}.json.gz", "wt", encoding="utf-8") as f:
        json.dump({"country": country, "label": regs.LABEL[country], "source": f"https://gov.example/{country}",
                   "fetched_at": "2026-12-09T00:00:00+00:00", "rows": rows}, f)


@pytest.fixture()
def lists(tmp_path, monkeypatch):
    monkeypatch.setattr(regs, "DIR", tmp_path)
    regs._index.cache_clear()
    _write(tmp_path, "uk", [["Wayve Technologies Ltd", "London", "Skilled Worker"],
                            ["Faculty Services Limited", "Edinburgh", "Skilled Worker"],
                            ["Crouch End Cafe Ltd T/A BEAM", "London", "Skilled Worker"],
                            ["iwoca Limited", "Leeds", "Skilled Worker"]])
    _write(tmp_path, "nl", [["Booking.com B.V.", "", "KvK 31047344"], ["Stream.io B.V.", "", "KvK 64009483"]])
    _write(tmp_path, "ca", [["Shopify Inc.", "Ottawa", "21231-Software engineers and designers (2026Q2)"]])
    _write(tmp_path, "us", [["SITECORE USA INC", "San Francisco", "FY2023: 2 initial H-1B approvals"]])
    yield tmp_path
    regs._index.cache_clear()


def test_names_compare_without_legal_suffixes_and_generic_tails():
    assert regs.key("Wayve Technologies Ltd") == regs.key("Wayve") == "wayve"
    assert regs.key("Booking.com B.V.") == regs.key("Booking.com") == "booking com"
    assert regs.key("Société Générale S.A.") == "societe generale"
    assert regs.key("Wayve Technologies Ltd", generic=False) == "wayve technologies"


def test_a_company_on_its_countrys_list_has_a_route(lists):
    r = vr.route("London", EN, "Software Engineer", "Wayve")
    assert r and r.kind == "register" and r.country == "uk" and "Wayve Technologies Ltd" in r.quote
    assert vr.route("Amsterdam, Netherlands", EN, "AI Engineer", "Stream").kind == "register"
    r = vr.route("Ottawa, ON", EN, "Software Developer", "Shopify")
    assert r and r.country == "canada" and "LMIA" in r.why
    r = vr.route("Remote (USA)", EN, "Customer Engineer", "Sitecore")   # no town named: the listed one is not asked
    assert r and "H-1B is a lottery" in r.why


def test_not_listed_wrong_country_or_an_internship_has_no_route(lists):
    assert vr.route("London", EN, "Software Engineer", "Oodle Finance") is None
    assert vr.route("Toronto, ON", EN, "Software Engineer", "Wayve") is None       # listed in the UK, not Canada
    assert vr.route("London", EN, "Software Engineer Intern", "Wayve") is None
    assert vr.route("London", EN + " We do not sponsor visas.", "Software Engineer", "Wayve") is None


def test_a_trading_name_or_a_one_word_name_in_another_town_does_not_match(lists):
    assert regs.lookup("Beam", "uk", "London") is None                 # a café trading as BEAM
    assert regs.lookup("Faculty", "uk", "London") is None              # "Faculty Services Limited", Edinburgh
    assert regs.lookup("Faculty", "uk", "Edinburgh").name == "Faculty Services Limited"
    assert regs.lookup("iwoca", "uk", "London").town == "Leeds"         # the exact registered name: any town


def test_no_file_no_route(tmp_path, monkeypatch):
    monkeypatch.setattr(regs, "DIR", tmp_path)
    regs._index.cache_clear()
    assert regs.lookup("Wayve", "uk", "London") is None


def test_a_listed_company_reaches_the_apply_list(eng, lists):  # noqa: F811
    with Session(eng) as s:
        _company(s, 1, "Wayve")
        _job(s, 1, "Wayve", location="London", description=EN, salary_max_lpa=None)
        _company(s, 2, "Oodle Finance")
        _job(s, 2, "Oodle Finance", location="London", description=EN, salary_max_lpa=None)
        s.commit()
    out = today10.run(now=NOW, recheck=False, link_check=False)
    assert [r["company"] for r in out["roles"]] == ["Wayve"]
    with Session(eng) as s:
        card = today10.listing(s)[0]
    assert card["eligibility"] == "visa_route" and "UK register of licensed sponsors" in card["eligibility_why"]


# ------------------------------------------------------------------ the parsers, on small copies of each list

class _Resp:
    def __init__(self, text=None, content=None, data=None):
        self.text, self.content, self._data = text, content if content is not None else (text or "").encode(), data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


class _Http:
    def __init__(self, pages):
        self.pages = pages

    def get(self, url, **_):
        return self.pages[next(k for k in self.pages if url.startswith(k))]


def _xlsx(rows):
    strings = sorted({v for r in rows for v in r})
    ix = {v: i for i, v in enumerate(strings)}
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    sst = f"<sst {ns}>" + "".join(f"<si><t>{v}</t></si>" for v in strings) + "</sst>"
    sheet = f"<worksheet {ns}><sheetData>" + "".join(
        f'<row r="{n}">' + "".join(f'<c t="s"><v>{ix[v]}</v></c>' for v in r) + "</row>"
        for n, r in enumerate(rows, 1)) + "</sheetData></worksheet>"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/sharedStrings.xml", sst)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return buf.getvalue()


def test_the_four_parsers():
    csv_url = "https://assets.publishing.service.gov.uk/media/x/Register.csv"
    http = _Http({
        regs.UK_PAGE: _Resp(f'<a href="{csv_url}">CSV</a>'),
        csv_url: _Resp("Organisation Name,Town/City,County,Type & Rating,Route\n"
                       "Wayve Technologies Ltd,London,,Worker (A rating),Skilled Worker\n"
                       "Some Charity,Leeds,,Temporary Worker (A rating),Charity Worker\n"),
        regs.NL_PAGE: _Resp("<table>" + "".join(f'<tr><th scope="row">Co {i} B.V.</th><td>{i}</td></tr>'
                                                for i in range(1200)) + "</table>"),
        regs.CA_API: _Resp(data={"result": {"resources": [
            {"format": "XLSX", "url": "https://open.canada.ca/x/tfwp_2026q2_pos_en.xlsx"}]}}),
        "https://open.canada.ca/x/": _Resp(content=_xlsx([
            ["Employers Who Were Issued a Positive LMIA"],
            ["Province/Territory", "Program Stream", "Employer", "Address", "Occupation", "Incorporate Status",
             "Approved LMIAs", "Approved Positions"],
            ["Ontario", "Global Talent Stream", "Shopify Inc.", "Ottawa, ON K2P", "21231-Software engineers and designers",
             "Corporation", "1", "1"],
            ["Ontario", "High Wage", "A Farm Ltd", "Guelph, ON", "84120-Nursery and greenhouse labourers", "Unknown",
             "1", "1"]])),
        regs.US_PAGE: _Resp('<a href="/sites/default/files/document/data/h1b_datahubexport-2023.csv">2023</a>'),
        "https://www.uscis.gov/sites/": _Resp('"Fiscal Year",Employer,"Initial Approval","Initial Denial",State,City\n'
                                              '2023,STRIPE INC,7,0,CA,SOUTH SAN FRANCISCO\n2023,NOBODY LLC,0,1,TX,AUSTIN\n'),
    })
    assert regs.fetch_uk(http)[1] == [["Wayve Technologies Ltd", "London", "Skilled Worker"]]
    assert len(regs.fetch_nl(http)[1]) == 1200
    ca = regs.fetch_ca(http)[1]
    assert ca == [["Shopify Inc.", "Ottawa", "21231-Software engineers and designers (2026Q2)"]]
    assert regs.fetch_us(http)[1] == [["STRIPE INC", "South San Francisco", "FY2023: 7 initial H-1B approvals"]]


# ------------------------------------------------------------------ the companies, not just Apply

def test_a_visa_route_lifts_the_company_score(lists):
    from datetime import datetime

    from jobhunter import company_score as cs
    from jobhunter.db import Company, Job

    def parts(name, loc):
        c = Company(id=1, name=name)
        j = Job(id=1, company_id=1, company_name=name, title="Software Engineer", location=loc, description=EN,
                url="https://x", source="t", eligibility_level="fresher")
        p = cs.score_company(c, [j], datetime(2026, 12, 9))
        return p, cs.apply_score(j, c, p)

    listed, listed_role = parts("Wayve", "London")
    other, other_role = parts("Oodle Finance", "London")
    assert listed.why["remote"]["label"] == vr.LABEL and listed.R == vr.WEIGHT and listed.G == 1.0
    assert other.why["remote"]["label"] == "region_locked" and other.G == 0.3
    assert listed.score() > other.score() and listed_role > other_role


def test_a_listed_company_is_a_target_and_its_role_passes_the_csv_gate(lists):
    from datetime import datetime

    from jobhunter import csvout, remote
    from jobhunter.db import Company, Job

    j = Job(company_id=1, company_name="Wayve", title="Software Engineer", location="London", description=EN,
            url="https://x", source="t", eligibility_level="fresher")
    assert remote.qualifying(j)
    j2 = Job(company_id=2, company_name="Oodle Finance", title="Software Engineer", location="London",
             description=EN, url="https://y", source="t")
    assert not remote.qualifying(j2)
    c = Company(id=1, name="Wayve", company_score=50)
    now = datetime(2026, 12, 9)
    assert "cannot hire from India" not in (csvout.role_ok(j, c, now) or "")
    assert csvout.role_ok(j, c, now, visa_route=False).startswith("cannot hire from India")


def test_the_company_id_set_takes_companies_with_a_route(lists):
    rows = [(1, "London", "Software Engineer", "Wayve", EN),
            (2, "London", "Software Engineer", "Oodle Finance", EN),
            (3, "Berlin", "Backend Engineer", "Anyone", EN),
            (4, "Paris", "Software Engineer", "Wayve", EN),                    # no route in France: no list, not open
            (5, "London", "Account Executive", "Wayve", EN)]                    # not a software role
    assert vr.company_ids(rows) == {1, 3}
