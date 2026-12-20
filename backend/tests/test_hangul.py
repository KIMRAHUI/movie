import pytest

from backend.app.services.hangul import initial_of, title_matches


@pytest.mark.parametrize(
    ("query", "title"),
    [
        ("기생충", "기생충"),
        ("생충", "기생충"),
        ("ㄱㅅㅊ", "기생충"),
        ("ㄱ생충", "기생충"),
        ("ㅅㅊ", "기생충"),
        ("ㅇㅂㅌ", "아바타: 물의 길"),
        ("물의길", "아바타: 물의 길"),
        ("ㅁㅇㄱ", "아바타: 물의 길"),
        ("f1", "F1 더 무비"),
        ("ㄷㅁㅂ", "F1 더 무비"),
        ("", "아무 영화"),
    ],
)
def test_맞는_검색어(query: str, title: str) -> None:
    assert title_matches(query, title)


@pytest.mark.parametrize(
    ("query", "title"),
    [
        ("ㄴㅅㅊ", "기생충"),
        ("기생충2", "기생충"),
        ("ㄱㅅㅊㅇ", "기생충"),
        ("봉준호", "기생충"),
    ],
)
def test_맞지_않는_검색어(query: str, title: str) -> None:
    assert not title_matches(query, title)


def test_초성_추출() -> None:
    assert initial_of("기") == "ㄱ"
    assert initial_of("힣") == "ㅎ"
    assert initial_of("A") == "a"
    assert initial_of("1") == "1"
