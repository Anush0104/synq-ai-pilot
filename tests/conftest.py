import json
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="session")
def credentials():
    credentials_path = (
        Path(__file__).resolve().parents[1]
        / ".local_credentials.json"
    )
    return json.loads(
        credentials_path.read_text(encoding="utf-8")
    )


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def unique_id():
    def generate(prefix):
        return f"{prefix}-{uuid.uuid4().hex}"

    return generate
