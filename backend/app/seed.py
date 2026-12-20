"""
서버 시작 시 DB가 비어 있으면 데모 데이터(영화 3편, 리뷰 36개)를 넣는다.
Streamlit Community Cloud는 재시작하면 SQLite 파일이 사라지므로,
시작할 때마다 이 함수가빈 DB를 다시 채운다.
리뷰의 감성 점수는 사용자가 쓴 것과 같은 분석기로 계산해서 저장한다.
"""

import logging
from datetime import timedelta

from sqlalchemy import func
from sqlmodel import Session, select

from backend.app.config import Settings
from backend.app.models import Movie, Review, User, utcnow
from backend.app.routers.movies import get_or_create_genres
from backend.app.seed_data import SEED_MOVIES
from backend.app.services.auth import hash_password
from backend.app.services.sentiment import SentimentAnalyzer

logger = logging.getLogger(__name__)


def seed_demo_data(session: Session, analyzer: SentimentAnalyzer) -> bool:
    """영화가 하나도 없을 때만 시드를 넣는다. 넣었으면 True, 건너뛰었으면 False."""
    movie_count = session.exec(select(func.count()).select_from(Movie)).one()
    if movie_count > 0:
        return False

    now = utcnow()
    review_count = 0
    for movie_index, data in enumerate(SEED_MOVIES):
        movie = Movie(
            title=data.title,
            release_date=data.release_date,
            director=data.director,
            poster_url=data.poster_url,
            overview=data.overview,
            tmdb_id=data.tmdb_id,
        )
        movie.genres = get_or_create_genres(session, list(data.genres))
        session.add(movie)
        session.flush()  # movie.id를 받아 둔다
        assert movie.id is not None

        for review_index, (author, content) in enumerate(data.reviews):
            result = analyzer.predict(content)
            # 최신 리뷰 목록에 영화가 섞여 보이도록 작성 시각을 영화마다 조금씩 어긋나게 둔다
            hours_ago = (len(data.reviews) - review_index) * 9 + movie_index * 3
            session.add(
                Review(
                    movie_id=movie.id,
                    author_name=author,
                    content=content,
                    sentiment_label=result.label,
                    positive_prob=result.positive_prob,
                    sentiment_score=result.score,
                    model_version=result.model_version,
                    created_at=now - timedelta(hours=hours_ago),
                )
            )
            review_count += 1
    session.commit()
    logger.info("시드 데이터 입력: 영화 %d편, 리뷰 %d개", len(SEED_MOVIES), review_count)
    return True


def seed_admin_user(session: Session, settings: Settings) -> bool:
    """환경 변수에 관리자 닉네임·비밀번호가 모두 있고 아직 계정이 없으면 첫 관리자 계정을 만든다."""
    if not settings.admin_nicknames or not settings.admin_password:
        return False
    nickname = settings.admin_nicknames[0]
    existing = session.exec(select(User.id).where(User.nickname == nickname)).first()
    if existing is not None:
        return False
    session.add(User(nickname=nickname, password_hash=hash_password(settings.admin_password)))
    session.commit()
    logger.info("관리자 계정 시드 생성: nickname=%s", nickname)
    return True
