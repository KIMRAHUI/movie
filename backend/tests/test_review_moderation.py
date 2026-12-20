"""관리자 리뷰 신고 처리와 리뷰 조회 필터(영화별·날짜별) 테스트."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from backend.app.models import Review, ReviewRemoval

REVIEWS = "/api/v1/reviews"
NOTICE = "신고로 삭제된 리뷰입니다."


def post_review(client: TestClient, movie_id: int, content: str) -> int:
    response = client.post(REVIEWS, json={"movie_id": movie_id, "content": content})
    assert response.status_code == 201, response.text
    review_id: int = response.json()["id"]
    return review_id


def add_movie(client: TestClient, admin_headers: dict[str, str], title: str) -> int:
    response = client.post(
        "/api/v1/movies",
        json={"title": title, "release_date": "2020-01-01"},
        headers=admin_headers,
    )
    movie_id: int = response.json()["id"]
    return movie_id


def set_created_at(client: TestClient, review_id: int, moment: datetime) -> None:
    with Session(client.app.state.engine) as session:  # type: ignore[attr-defined]
        review = session.get(Review, review_id)
        assert review is not None
        review.created_at = moment
        session.add(review)
        session.commit()


def test_관리자가_리뷰를_신고_처리하면_안내_문구로_바뀐다(
    client: TestClient, admin_headers: dict[str, str], movie_id: int
) -> None:
    review_id = post_review(client, movie_id, "정말 좋았어요 최고")

    response = client.post(f"{REVIEWS}/{review_id}/remove", headers=admin_headers)

    assert response.status_code == 200
    assert response.json()["removed"] is True
    assert response.json()["content"] == NOTICE
    for body in (
        client.get(f"{REVIEWS}/{review_id}").json(),
        client.get(REVIEWS).json()[0],
        client.get(f"/api/v1/movies/{movie_id}/reviews").json()[0],
    ):
        assert body["removed"] is True
        assert body["content"] == NOTICE
        assert "좋았어요" not in str(body)


def test_신고_처리는_관리자만_할_수_있다(client: TestClient, movie_id: int) -> None:
    review_id = post_review(client, movie_id, "정말 좋았어요 최고")
    anonymous = TestClient(client.app)

    assert anonymous.post(f"{REVIEWS}/{review_id}/remove").status_code == 401
    assert client.post(f"{REVIEWS}/{review_id}/remove").status_code == 403
    assert client.get(f"{REVIEWS}/{review_id}").json()["removed"] is False


def test_없는_리뷰는_404이고_두번_처리해도_같은_결과다(
    client: TestClient, admin_headers: dict[str, str], movie_id: int
) -> None:
    assert client.post(f"{REVIEWS}/999/remove", headers=admin_headers).status_code == 404
    review_id = post_review(client, movie_id, "정말 좋았어요 최고")

    first = client.post(f"{REVIEWS}/{review_id}/remove", headers=admin_headers)
    second = client.post(f"{REVIEWS}/{review_id}/remove", headers=admin_headers)

    assert first.status_code == second.status_code == 200
    assert second.json()["removed"] is True


def test_가려진_리뷰는_평점_계산에서_빠진다(
    client: TestClient, admin_headers: dict[str, str], movie_id: int
) -> None:
    good = post_review(client, movie_id, "정말 좋았어요 최고")  # 9.0점
    post_review(client, movie_id, "별로였어요 지루함")  # 1.0점
    assert client.get(f"/api/v1/movies/{movie_id}/rating").json()["rating"] == 5.0

    client.post(f"{REVIEWS}/{good}/remove", headers=admin_headers)

    rating = client.get(f"/api/v1/movies/{movie_id}/rating").json()
    assert rating["rating"] == 1.0
    assert rating["review_count"] == 1
    assert client.get(f"/api/v1/movies/{movie_id}").json()["review_count"] == 1


def test_모든_리뷰가_가려지면_평점이_비어_있다(
    client: TestClient, admin_headers: dict[str, str], movie_id: int
) -> None:
    review_id = post_review(client, movie_id, "정말 좋았어요 최고")

    client.post(f"{REVIEWS}/{review_id}/remove", headers=admin_headers)

    rating = client.get(f"/api/v1/movies/{movie_id}/rating").json()
    assert rating["rating"] is None
    assert rating["review_count"] == 0


def test_가려진_리뷰는_수정할_수_없고_작성자가_삭제할_수는_있다(
    client: TestClient, admin_headers: dict[str, str], movie_id: int
) -> None:
    review_id = post_review(client, movie_id, "정말 좋았어요 최고")
    client.post(f"{REVIEWS}/{review_id}/remove", headers=admin_headers)

    edit = client.patch(f"{REVIEWS}/{review_id}", json={"content": "고쳐 쓴 리뷰입니다 좋아요"})
    delete = client.delete(f"{REVIEWS}/{review_id}")

    assert edit.status_code == 409
    assert delete.status_code == 204
    assert client.get(f"{REVIEWS}/{review_id}").status_code == 404


def test_영화별로_리뷰를_모아_볼_수_있다(
    client: TestClient, admin_headers: dict[str, str], movie_id: int
) -> None:
    other = add_movie(client, admin_headers, "다른 영화")
    post_review(client, movie_id, "정말 좋았어요 최고")
    post_review(client, other, "이 영화도 좋았어요")

    response = client.get(REVIEWS, params={"movie_id": other})

    assert [review["movie_id"] for review in response.json()] == [other]
    assert response.headers["X-Total-Count"] == "1"


def test_날짜별_조회는_한국_시간_기준_하루다(client: TestClient, movie_id: int) -> None:
    before = post_review(client, movie_id, "전날 밤에 쓴 리뷰 좋아요")
    inside = post_review(client, movie_id, "자정 직후에 쓴 리뷰 좋아요")
    midnight = post_review(client, movie_id, "한국 시간 자정에 쓴 리뷰 좋아요")
    after = post_review(client, movie_id, "다음 날 쓴 리뷰 좋아요")
    # 한국 시간 2026-12-20은 UTC로 12-19 15:00 ~ 12-20 14:59:59
    set_created_at(client, before, datetime(2026, 12, 19, 14, 59, 59, tzinfo=UTC))
    set_created_at(client, midnight, datetime(2026, 12, 19, 15, 0, 0, tzinfo=UTC))
    set_created_at(client, inside, datetime(2026, 12, 20, 14, 59, 59, tzinfo=UTC))
    set_created_at(client, after, datetime(2026, 12, 20, 15, 0, 0, tzinfo=UTC))

    response = client.get(REVIEWS, params={"day": "2026-12-20"})

    assert {review["id"] for review in response.json()} == {midnight, inside}
    assert response.headers["X-Total-Count"] == "2"


def test_영화와_날짜를_함께_걸_수_있다(
    client: TestClient, admin_headers: dict[str, str], movie_id: int
) -> None:
    other = add_movie(client, admin_headers, "다른 영화")
    mine = post_review(client, movie_id, "정말 좋았어요 최고")
    theirs = post_review(client, other, "이 영화도 좋았어요")
    for review_id in (mine, theirs):
        set_created_at(client, review_id, datetime(2026, 12, 20, 3, 0, tzinfo=UTC))

    response = client.get(REVIEWS, params={"movie_id": other, "day": "2026-12-20"})

    assert [review["id"] for review in response.json()] == [theirs]
    assert client.get(REVIEWS, params={"day": "2026-12-21"}).json() == []


def test_날짜_형식이_틀리면_422(client: TestClient) -> None:
    assert client.get(REVIEWS, params={"day": "어제"}).status_code == 422


def test_리뷰가_지워지면_신고_처리_기록도_함께_지워진다(
    client: TestClient, admin_headers: dict[str, str], movie_id: int
) -> None:
    review_id = post_review(client, movie_id, "정말 좋았어요 최고")
    client.post(f"{REVIEWS}/{review_id}/remove", headers=admin_headers)

    assert client.delete(f"{REVIEWS}/{review_id}").status_code == 204

    with Session(client.app.state.engine) as session:  # type: ignore[attr-defined]
        assert session.exec(select(ReviewRemoval)).all() == []


def test_영화_제목이나_초성으로_리뷰를_찾는다(
    client: TestClient, admin_headers: dict[str, str], movie_id: int
) -> None:
    other = add_movie(client, admin_headers, "인터스텔라")
    post_review(client, movie_id, "정말 좋았어요 최고")
    post_review(client, other, "이 영화도 좋았어요")

    by_initial = client.get(REVIEWS, params={"q": "ㄱㅅㅊ"})
    by_title = client.get(REVIEWS, params={"q": "인터"})
    nothing = client.get(REVIEWS, params={"q": "없는영화"})

    assert [review["movie_id"] for review in by_initial.json()] == [movie_id]
    assert by_initial.headers["X-Total-Count"] == "1"
    assert [review["movie_id"] for review in by_title.json()] == [other]
    assert nothing.json() == []
    assert nothing.headers["X-Total-Count"] == "0"
    assert len(client.get(REVIEWS, params={"q": "  "}).json()) == 2  # 빈 검색어는 전체
