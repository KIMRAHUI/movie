"""테스트 공용 픽스처. 매 테스트마다 빈 메모리 DB로 새 앱을 만든다."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from backend.app.db import build_engine
from backend.app.main import create_app


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = create_app(engine=build_engine("sqlite://"))
    with TestClient(app) as test_client:  # with 를 써야 lifespan(테이블 생성)이 실행된다
        yield test_client
