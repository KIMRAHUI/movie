"""화면에 보여 줄 문자열을 만드는 순수 함수 모음 (Streamlit 없이 테스트할 수 있다)."""

import re
from datetime import datetime
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
SENTIMENT_LABELS = {"positive": "긍정", "neutral": "중립", "negative": "부정"}


def format_temperature(rating: float | None) -> str | None:
    """리뷰 감성 점수(0~10)를 '리뷰 온도'(0~100°)로 바꾼다. 7.4점 → '74°'. 리뷰가 없으면 None."""
    return None if rating is None else f"{rating * 10:.0f}°"


def format_rating(rating: float | None, review_count: int) -> str:
    temperature = format_temperature(rating)
    if temperature is None or review_count == 0:
        return "아직 리뷰가 없어요"
    return f"리뷰 온도 {temperature} · {review_count}개"


def format_year(release_date: str | None) -> str:
    """'2019-05-30' → '2019'. 개봉일이 없으면 '개봉일 미상'."""
    return release_date[:4] if release_date else "개봉일 미상"


def escape_markdown(text: str) -> str:
    """제목에 *, _, $ 같은 문자가 있어도 서식으로 해석되지 않게 막는다."""
    return re.sub(r"([\\`*_{}\[\]()#+!$~|<>])", r"\\\1", text)


def format_datetime(iso_text: str) -> str:
    """서버가 보낸 UTC 시각(ISO 8601)을 한국 시간 'YYYY-MM-DD HH:MM'으로 바꾼다."""
    moment = datetime.fromisoformat(iso_text.replace("Z", "+00:00"))
    return moment.astimezone(KST).strftime("%Y-%m-%d %H:%M")


def format_sentiment(label: str, score: float) -> str:
    """'긍정 · 9.9점' 형태로 감성 분석 결과를 한 줄로 만든다."""
    return f"{SENTIMENT_LABELS.get(label, label)} · {score:.1f}점"
