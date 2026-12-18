"""DB 엔진과 세션"""

import logging
import sqlite3
from collections.abc import Iterator
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

logger = logging.getLogger(__name__)


@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
    """SQLite는 외래키 제약이 기본으로 꺼져 있어서 연결할 때마다 켠다 (ON DELETE CASCADE용)."""
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def build_engine(database_url: str) -> Engine:
    """SQLite면 멀티스레드 옵션을 켜고, 메모리 DB면 연결 하나를 공유한다(테스트용)."""
    if not database_url.startswith("sqlite"):
        return create_engine(database_url)
    connect_args = {"check_same_thread": False}
    if database_url in ("sqlite://", "sqlite:///:memory:"):
        return create_engine(database_url, connect_args=connect_args, poolclass=StaticPool)
    return create_engine(database_url, connect_args=connect_args)


def create_db_and_tables(engine: Engine) -> None:
    from backend.app import models  # noqa: F401  (테이블 메타데이터를 등록하려고 import)

    SQLModel.metadata.create_all(engine)
    logger.info("DB 테이블 준비 완료: %s", engine.url.render_as_string(hide_password=True))


def get_session(request: Request) -> Iterator[Session]:
    """요청마다 새 세션을 열고 응답 후 닫는다. 엔진은 app.state에 둬서 테스트에서 바꿔 끼운다."""
    with Session(request.app.state.engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]
