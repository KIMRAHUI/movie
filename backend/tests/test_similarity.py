from fastapi.testclient import TestClient

from backend.app.services.similarity import MovieFeatures, bigrams, rank_similar


def features(
    movie_id: int, genres: set[str], director: str | None = None, overview: str | None = None
) -> MovieFeatures:
    return MovieFeatures(movie_id, frozenset(genres), director, overview)


def test_장르가_더_많이_겹치는_영화가_먼저_나온다() -> None:
    target = features(1, {"SF", "모험", "드라마"})

    ranked = rank_similar(
        target,
        [features(2, {"SF"}), features(3, {"SF", "모험", "드라마"}), features(4, {"로맨스"})],
    )

    assert [movie_id for movie_id, _ in ranked] == [3, 2]  # 장르가 안 겹치는 4번은 빠진다


def test_줄거리가_비슷하면_장르가_달라도_점수가_오른다() -> None:
    target = features(1, {"드라마"}, overview="가족이 모두 일자리를 구하지 못해 막막한 상황")
    similar = features(2, {"코미디"}, overview="가족이 모두 일자리를 구하려고 애쓰는 이야기")
    unrelated = features(3, {"코미디"}, overview="우주 비행사가 행성을 탐험한다")

    ranked = dict(rank_similar(target, [similar, unrelated]))

    assert 2 in ranked
    assert ranked.get(3, 0) < ranked[2]


def test_같은_감독이면_가산점() -> None:
    target = features(1, {"드라마"}, director="봉준호")

    ranked = dict(
        rank_similar(target, [features(2, {"드라마"}, "봉준호"), features(3, {"드라마"}, "다른")])
    )

    assert ranked[2] > ranked[3]


def test_자기_자신은_제외하고_limit만큼만() -> None:
    target = features(1, {"SF"})
    others = [features(n, {"SF"}) for n in range(1, 10)]

    ranked = rank_similar(target, others, limit=3)

    assert len(ranked) == 3
    assert 1 not in [movie_id for movie_id, _ in ranked]


def test_bigram은_기호와_공백을_무시한다() -> None:
    assert bigrams("가 나!다") == bigrams("가나다")
    assert bigrams(None) == {}


def test_API는_비슷한_영화를_점수와_함께_돌려준다(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    def add(title: str, genres: list[str]) -> int:
        return int(
            client.post(
                "/api/v1/movies", json={"title": title, "genres": genres}, headers=admin_headers
            ).json()["id"]
        )

    base = add("기준 영화", ["SF", "모험"])
    close = add("비슷한 영화", ["SF", "모험"])
    add("상관없는 영화", ["로맨스"])

    response = client.get(f"/api/v1/movies/{base}/similar")

    assert response.status_code == 200
    body = response.json()
    assert [movie["id"] for movie in body] == [close]
    assert body[0]["similarity"] == 0.5
    assert body[0]["title"] == "비슷한 영화"


def test_없는_영화의_비슷한_영화는_404(client: TestClient) -> None:
    assert client.get("/api/v1/movies/999/similar").status_code == 404


def test_장르가_하나만_겹쳐도_같은_장르_영화로_추천된다() -> None:
    target = features(1, {"SF", "모험", "드라마", "액션"})

    ranked = rank_similar(target, [features(2, {"SF", "코미디", "가족", "음악"})])

    assert [movie_id for movie_id, _ in ranked] == [2]


def test_장르도_감독도_줄거리도_다르면_추천하지_않는다() -> None:
    target = features(1, {"SF"}, "가", "우주 비행사가 행성을 탐험한다")

    ranked = rank_similar(target, [features(2, {"로맨스"}, "나", "두 사람이 카페에서 만난다")])

    assert ranked == []
