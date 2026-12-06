import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def client(tmp_path, monkeypatch):
    from tests.fake_services import FakePlatform

    platform = FakePlatform()
    platform.start()
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("OCR_URL", f"http://127.0.0.1:{platform.port}/ocr/parse")
    monkeypatch.setenv("ONBOARDING_URL", f"http://127.0.0.1:{platform.port}/ingest")
    monkeypatch.setenv("OCR_BACKOFF_SECONDS", "0.01")
    monkeypatch.setenv("ONBOARDING_BACKOFF_SECONDS", "0.01")
    monkeypatch.setenv("OCR_TIMEOUT_SECONDS", "2")
    from app import db, ocr
    from app.main import app

    db.init()
    with TestClient(app) as test_client:
        test_client.platform = platform
        yield test_client
        ocr.join_all(timeout=5)
    platform.stop()
