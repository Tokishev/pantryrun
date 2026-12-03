"""Shared test fixtures. Every test gets its own empty in-memory database."""

import os

# Settings are read when app modules are imported, so set test values before importing them.
os.environ["SESSION_SECRET"] = "test-only-secret"
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["AMPLITUDE_API_KEY"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db import get_db, init_db, make_engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture
def engine():
    engine = make_engine("sqlite://")
    init_db(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine):
    with Session(engine) as session:
        yield session


@pytest.fixture
def client(engine):
    """A browser-like test client whose requests use the test database."""

    def test_db():
        with Session(engine, expire_on_commit=False) as db:
            yield db

    app.dependency_overrides[get_db] = test_db
    yield TestClient(app)
    app.dependency_overrides.clear()
