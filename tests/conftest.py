"""Shared set-up for the pytest suites: an isolated data folder, set before the app is imported."""
import os
import re
import sys
import tempfile
from pathlib import Path

import pytest

_DATA = tempfile.mkdtemp(prefix="aitools-tests-")
os.environ.setdefault("DATA_DIR", _DATA)
os.environ.setdefault("STORAGE_DIR", str(Path(_DATA) / "st"))
os.environ.setdefault("ADMIN_PASSCODE", "Tests-Admin-Code-1")
os.environ.setdefault("SECRET_KEY", "tests-only-secret-key-0123456789-abcdefghijklmnop")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402

PASSWORD = "Portfolio-Pass-2026!"


def browser(signed_in_as: str | None = None) -> TestClient:
    """A client that behaves like the page: it loads /portfolio (cookies: CSRF and the visitor token) and
    sends the page's CSRF token with every request, as base.html's fetch wrapper does."""
    c = TestClient(main.app)
    if signed_in_as:
        page = c.get("/")
        c.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', page.text).group(1)
        r = c.post("/auth/login", json={"username": signed_in_as, "password": PASSWORD})
        assert r.status_code == 200, r.text
    page = c.get("/portfolio")
    assert page.status_code == 200
    c.headers["X-CSRF-Token"] = re.search(r'name="csrf-token" content="([^"]+)"', page.text).group(1)
    return c


@pytest.fixture
def guest():
    return browser()


_users = iter(range(1, 10_000))


@pytest.fixture
def make_user():
    import db

    def make() -> tuple[TestClient, dict]:
        name = f"teacher{next(_users)}"
        user = db.create_user(name, PASSWORD, f"أ. معلم {name}")
        return browser(name), user
    return make
