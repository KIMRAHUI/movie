import logging

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app


def test_health_returns_ok() -> None:
    client = TestClient(create_app())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_request_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    client = TestClient(create_app())

    with caplog.at_level(logging.INFO, logger="backend.app.main"):
        client.get("/health")

    assert "GET /health -> 200" in caplog.text
