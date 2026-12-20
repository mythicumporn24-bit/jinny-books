"""Shared test fixtures.

Stable fixture names (other test files rely on these):
  db          - fresh SQLAlchemy session; all tables dropped/created per test
  company     - fake company, VAT registered from 2027-01-01, tax ID 0000000000000
  owner       - User(role=owner)
  staff       - User(role=staff)
  accountant  - User(role=accountant)
  client      - fake client company with 13-digit fake tax ID 0000000000001
Environment is configured BEFORE the app is imported.
"""
import datetime as dt
import os
import tempfile
from decimal import Decimal
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="noonbooks-test-"))
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP / 'test.db'}"
os.environ["FILES_DIR"] = str(_TMP / "files")
os.environ["ENABLE_SCHEDULER"] = "0"
os.environ["SECRET_KEY"] = "test"
os.environ["BASE_URL"] = "http://testserver"
os.environ.pop("ANTHROPIC_API_KEY", None)
os.environ.pop("LINE_CHANNEL_ACCESS_TOKEN", None)
(_TMP / "files").mkdir(parents=True, exist_ok=True)

import pytest  # noqa: E402

from app import db as app_db  # noqa: E402
from app import models as m  # noqa: E402
from app import services as s  # noqa: E402


@pytest.fixture
def db():
    app_db.Base.metadata.drop_all(app_db.engine)
    app_db.Base.metadata.create_all(app_db.engine)
    session = app_db.SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def company(db):
    c = s.get_company(db)
    c.name_th = "บริษัท ตัวอย่าง จำกัด"
    c.name_en = "Example Co., Ltd."
    c.tax_id = "0000000000000"
    c.branch = "00000"
    c.address_th = "1 ถนนตัวอย่าง กรุงเทพฯ 10000"
    c.address_en = "1 Example Road, Bangkok 10000"
    c.vat_registered = True
    c.vat_effective_date = dt.date(2027, 1, 1)
    c.vat_rate = Decimal("7.00")
    c.default_wht_rate = Decimal("2.00")
    c.efile_extension_until = dt.date(2027, 1, 31)
    c.auto_issue_receipts = True
    c.max_seats = 4
    db.flush()
    return c


@pytest.fixture
def owner(db, company):
    return s.add_user(db, None, "Owner", m.OWNER, lang="en")


@pytest.fixture
def staff(db, owner):
    return s.add_user(db, owner, "Staff", m.STAFF)


@pytest.fixture
def accountant(db, owner):
    return s.add_user(db, owner, "Accountant", m.ACCOUNTANT)


@pytest.fixture
def client(db, owner):
    return s.upsert_client(db, owner, "Fake Client Co., Ltd.", tax_id="0000000000001", branch="00000",
                           address="99 Fake Street, Bangkok")
