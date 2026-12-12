"""Tests use their own salesintel_test database, never the real one."""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from salesintel.config import settings
from salesintel.models import Base

TEST_DB = "salesintel_test"


@pytest.fixture(scope="session")
def engine():
    real = make_url(settings.database_url)
    with create_engine(real, isolation_level="AUTOCOMMIT").connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB}"))
        connection.execute(text(f"CREATE DATABASE {TEST_DB}"))
    engine = create_engine(real.set(database=TEST_DB))
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine):
    """A session whose changes are thrown away after each test."""
    with Session(engine) as session:
        yield session
        session.rollback()
