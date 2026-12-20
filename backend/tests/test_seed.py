import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func
from sqlmodel import Session, select

from backend.app.config import Settings, get_settings
from backend.app.db import build_engine, create_db_and_tables
from backend.app.main import create_app
from backend.app.models import Movie, Review, User
from backend.app.seed import seed_admin_user, seed_demo_data
from backend.app.seed_data import SEED_MOVIES
from backend.app.services.auth import verify_password
from backend.app.services.sentiment import CachedSentimentAnalyzer, KeywordSentimentAnalyzer


def test_seed_data_meets_mission_minimums() -> None:
    assert len(SEED_MOVIES) >= 3
    assert all(len(movie.reviews) >= 10 for movie in SEED_MOVIES)


def test_seed_fills_empty_db_once() -> None:
    engine = build_engine("sqlite://")
    create_db_and_tables(engine)
    analyzer = KeywordSentimentAnalyzer()

    with Session(engine) as session:
        assert seed_demo_data(session, analyzer) is True
        assert seed_demo_data(session, analyzer) is False  # 두 번째는 건너뛴다

        movie_count = session.exec(select(func.count()).select_from(Movie)).one()
        review_count = session.exec(select(func.count()).select_from(Review)).one()

    assert movie_count == len(SEED_MOVIES)
    assert review_count == sum(len(movie.reviews) for movie in SEED_MOVIES)


def test_app_seeds_on_startup_when_enabled(sentiment: CachedSentimentAnalyzer) -> None:
    app = create_app(engine=build_engine("sqlite://"), sentiment=sentiment, seed_demo=True)

    with TestClient(app) as client:
        movies = client.get("/api/v1/movies").json()
        latest = client.get("/api/v1/reviews").json()

    assert len(movies) == len(SEED_MOVIES)
    assert all(movie["rating"] is not None for movie in movies)
    assert len(latest) == 10


def test_seed_admin_user_is_idempotent() -> None:
    engine = build_engine("sqlite://")
    create_db_and_tables(engine)
    settings = Settings(admin_nicknames=["운영자", "부운영자"], admin_password="admin-pass1")

    with Session(engine) as session:
        assert seed_admin_user(session, settings) is True
        assert seed_admin_user(session, settings) is False  # 두 번째는 건너뛴다

        users = session.exec(select(User)).all()

    assert len(users) == 1
    assert users[0].nickname == "운영자"
    assert verify_password("admin-pass1", users[0].password_hash) is True


def test_seed_admin_user_skips_when_env_missing() -> None:
    engine = build_engine("sqlite://")
    create_db_and_tables(engine)

    with Session(engine) as session:
        assert seed_admin_user(session, Settings(admin_nicknames=[], admin_password="p")) is False
        assert (
            seed_admin_user(session, Settings(admin_nicknames=["운영자"], admin_password=None))
            is False
        )
        assert session.exec(select(func.count()).select_from(User)).one() == 0


def test_comma_separated_admin_nicknames_env(
    monkeypatch: pytest.MonkeyPatch, sentiment: CachedSentimentAnalyzer
) -> None:
    monkeypatch.setenv("ADMIN_NICKNAMES", "운영자1, 운영자2")
    monkeypatch.setenv("ADMIN_PASSWORD", "pass1234")
    get_settings.cache_clear()

    assert get_settings().admin_nicknames == ["운영자1", "운영자2"]
    app = create_app(engine=build_engine("sqlite://"), sentiment=sentiment)
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login", json={"nickname": "운영자1", "password": "pass1234"}
        )
        blocked = client.post(
            "/api/v1/auth/signup", json={"nickname": "운영자2", "password": "pass1234"}
        )

    assert login.status_code == 200
    assert login.json()["user"]["is_admin"] is True
    assert blocked.status_code == 409
