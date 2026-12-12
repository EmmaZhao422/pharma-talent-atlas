"""Shared pytest fixtures.

``tests/fixtures`` holds REAL payloads recorded on 2026-12-12 with an honest, rate-limited
client (see tests/fixtures/README.md). Anything synthetic in the test-suite is built inline
in the test and named ``synthetic_*`` / documented as such.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
CRAWL_DATE = dt.date(2026, 12, 12)


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture()
def crawl_date() -> dt.date:
    return CRAWL_DATE
