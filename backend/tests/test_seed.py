from fastapi.testclient import TestClient
from sqlalchemy import func
from sqlmodel import Session, select

from backend.app.db import build_engine, create_db_and_tables
from backend.app.main import create_app
from backend.app.models import Movie, Review
from backend.app.seed import seed_demo_data
from backend.app.seed_data import SEED_MOVIES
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
