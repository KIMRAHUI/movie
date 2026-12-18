from frontend.format import (
    escape_markdown,
    format_datetime,
    format_rating,
    format_sentiment,
    format_temperature,
    format_year,
)


def test_format_rating() -> None:
    assert format_rating(7.44, 12) == "리뷰 온도 74° · 12개"
    assert format_rating(None, 0) == "아직 리뷰가 없어요"


def test_format_year() -> None:
    assert format_year("2019-05-30") == "2019"
    assert format_year(None) == "개봉일 미상"


def test_escape_markdown_blocks_formatting_characters() -> None:
    assert escape_markdown("A*B_C$1") == r"A\*B\_C\$1"
    assert escape_markdown("콘티넨탈 '25") == "콘티넨탈 '25"


def test_format_datetime_converts_utc_to_korea_time() -> None:
    assert format_datetime("2026-12-18T05:02:13.194163Z") == "2026-12-18 14:02"
    assert format_datetime("2026-12-18T20:30:00+00:00") == "2026-12-19 05:30"


def test_format_sentiment() -> None:
    assert format_sentiment("positive", 9.99) == "긍정 · 10.0점"
    assert format_sentiment("negative", 0.5) == "부정 · 0.5점"
    assert format_sentiment("neutral", 5) == "중립 · 5.0점"


def test_format_temperature_scales_score_to_degrees() -> None:
    assert format_temperature(7.44) == "74°"
    assert format_temperature(10.0) == "100°"
    assert format_temperature(None) is None
