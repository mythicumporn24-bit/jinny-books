import os
import re
import tempfile

_tmp = tempfile.mkdtemp()
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp}/web.db")
os.environ.setdefault("FILES_DIR", f"{_tmp}/files")
os.environ["ENABLE_SCHEDULER"] = "0"
os.environ["OWNER_SETUP_TOKEN"] = "setup-tok"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import models as m, services, web_links  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402

settings.owner_setup_token = "setup-tok"
PAGES = ["/", "/cash", "/year", "/jobs", "/documents", "/documents/new", "/income", "/expenses", "/inbox", "/profit", "/tax",
         "/tawi50", "/reports", "/clients", "/personal", "/team"]


@pytest.fixture(scope="module")
def web():
    init_db()
    with TestClient(app) as c:
        yield c


def login(c, role):
    db = SessionLocal()
    u = db.query(m.User).filter_by(role=role, active=True).first()
    if u is None:
        u = services.add_user(db, None, role.title(), role)
        db.commit()
    tok = web_links.login_token(u)
    db.close()
    c.cookies.clear()
    r = c.get(f"/login/{tok}", follow_redirects=False)
    assert r.status_code == 303 and "nb_session" in r.headers.get("set-cookie", "")
    return u


def test_unauth_redirects(web):
    client = web
    client.cookies.clear()
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/welcome")


def test_setup_creates_owner(web):
    client = web
    assert client.get("/setup/wrong").status_code == 404
    r = client.post("/setup/setup-tok", data={"name_th": "บริษัท ทดสอบ จำกัด", "name_en": "Test Co", "owner_name": "Noon"})
    assert r.status_code == 200 and re.search(r"/link \d{6}", r.text)
    assert client.get("/setup/setup-tok").status_code == 404  # only once


def test_owner_pages_and_flow(web):
    client = web
    login(web, "owner")
    for p in PAGES:
        r = client.get(p)
        assert r.status_code == 200, (p, r.text[:500])
    r = client.post("/clients", data={"name": "Brand A", "tax_id": "0105551234567", "branch": "00000"})
    assert r.status_code == 200
    db = SessionLocal()
    cl = db.query(m.Client).filter_by(name="Brand A").one()
    db.close()
    r = client.post("/documents/new", data={"doc_type": "INV", "client_id": str(cl.id), "issue_date": "2026-12-01",
                                             "desc1": "IG post", "qty1": "1", "price1": "10000"}, follow_redirects=False)
    assert r.status_code == 303, r.text[:500]
    did = int(r.headers["location"].split("/")[2].split("?")[0])
    assert client.get(f"/documents/{did}").status_code == 200
    client.post(f"/documents/{did}/confirm")
    db = SessionLocal()
    doc = db.get(m.Document, did)
    assert doc.status == "issued", doc.status
    net = doc.net_expected
    db.close()
    r = client.post(f"/documents/{did}/pay", data={"cash": str(net), "date": "2026-12-10"})
    assert r.status_code == 200
    db = SessionLocal()
    assert db.query(m.Payment).filter_by(invoice_id=did).count() == 1
    db.close()
    r = client.get(f"/d/{web_links.pdf_token(did)}")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/pdf")
    for p in PAGES:
        assert client.get(p).status_code == 200, p
    assert client.get("/files/../../etc/passwd").status_code in (404, 400)


def test_staff_blocked(web):
    client = web
    login(web, "staff")
    assert client.get("/personal").status_code == 404
    assert client.get("/team").status_code == 404
    assert client.get("/").status_code == 200
    assert client.get("/profit").status_code == 403


def test_lang_toggle(web):
    client = web
    login(web, "owner")
    client.post("/lang")
    assert client.get("/").status_code == 200


def test_other_roles_pages(web):
    for role, pages in (("staff", ["/", "/jobs", "/documents", "/expenses", "/inbox", "/tawi50", "/clients", "/income"]),
                        ("accountant", ["/", "/profit", "/tax", "/reports", "/expenses", "/tawi50"])):
        login(web, role)
        for p in pages:
            assert web.get(p).status_code == 200, (role, p)
    r = web.post("/expenses", data={"date": "2026-12-05", "vendor": "Shop", "total": "107", "vat_included": "1", "category": "other"})
    assert r.status_code == 200 and "Shop" in r.text and "cat=err" not in str(r.url)
    r = web.post("/inbox", files=[("files", ("a.png", b"\x89PNG..", "image/png"))])
    assert r.status_code == 200 and "a.png" in r.text


def test_snap_receipt_prefills_expense(web):
    pytest.importorskip("pypdf")
    from weasyprint import HTML
    client = web
    login(client, "owner")
    lines = ["ร้านอุปกรณ์ถ่ายภาพ จำกัด", "เลขประจำตัวผู้เสียภาษี 0105561111111", "เลขที่ TI-7781 วันที่ 02/12/2569",
             "ไฟสตูดิโอ 2,000.00", "ภาษีมูลค่าเพิ่ม 7% 140.00", "รวมทั้งสิ้น 2,140.00"]
    pdf_bytes = HTML(string="".join(f"<p>{x}</p>" for x in lines)).write_pdf()
    r = client.post("/expenses/scan", files={"files": ("bill.pdf", pdf_bytes, "application/pdf")}, follow_redirects=False)
    assert r.status_code == 303 and "from_inbox=" in r.headers["location"]
    page = client.get(r.headers["location"]).text
    assert 'value="2140.00"' in page and 'value="140.00"' in page and 'value="0105561111111"' in page
    assert 'value="2026-12-02"' in page and "TI-7781" in page
    assert client.get("/inbox?status=new").text.count("✨") >= 1
