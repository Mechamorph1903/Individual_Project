from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import main
from database import Base

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def client(tmp_path, monkeypatch):
    # 1. A brand-new SQLite file inside pytest's temporary folder for this test
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False, "timeout": 15})

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")   

    Base.metadata.create_all(engine)
    TestSession = sessionmaker(bind=engine)

    # 2. Swap your getDb dependency for one that uses the test database
    def override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    main.app.dependency_overrides[main.getDb] = override_get_db

    # 3. Point uploads at a temporary blob folder (this is why you made BLOB_DIR)
    monkeypatch.setattr(main, "BLOB_DIR", tmp_path / "blobs")

    with TestClient(main.app) as c:
        yield c          # ← the test runs here

    # 4. Clean up after the test
    main.app.dependency_overrides.clear()
    engine.dispose()