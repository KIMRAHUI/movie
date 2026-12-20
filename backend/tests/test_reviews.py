from fastapi.testclient import TestClient

from backend.tests.helpers import auth_headers

MOVIES = "/api/v1/movies"
REVIEWS = "/api/v1/reviews"


def post_review(client: TestClient, movie_id: int, content: str, author: str = "관객") -> dict:
    response = client.post(
        REVIEWS, json={"movie_id": movie_id, "author_name": author, "content": content}
    )
    assert response.status_code == 201, response.text
    body: dict = response.json()
    return body


def test_create_review_runs_sentiment(client: TestClient, movie_id: int) -> None:
    body = post_review(client, movie_id, "연기가   정말 좋았어요\n최고")

    assert body["content"] == "연기가 정말 좋았어요 최고"  # 공백 정리
    assert body["movie_title"] == "기생충"
    assert body["sentiment"] == {
        "label": "positive",
        "positive_prob": 0.9,
        "score": 9.0,
        "model_version": "fake-v1",
    }


def test_create_review_validation(client: TestClient, movie_id: int) -> None:
    unknown_movie = client.post(
        REVIEWS, json={"movie_id": 999, "author_name": "관객", "content": "좋은 영화였어요"}
    )
    too_short = client.post(
        REVIEWS, json={"movie_id": movie_id, "author_name": "관객", "content": "짧음"}
    )

    assert unknown_movie.status_code == 404
    assert too_short.status_code == 422


def test_rating_is_average_of_sentiment_scores(client: TestClient, movie_id: int) -> None:
    post_review(client, movie_id, "정말 좋은 영화")  # 9.0
    post_review(client, movie_id, "좋았지만 길어요")  # 9.0
    post_review(client, movie_id, "시간이 아까웠어요")  # 1.0

    rating = client.get(f"{MOVIES}/{movie_id}/rating").json()
    movie = client.get(f"{MOVIES}/{movie_id}").json()

    assert rating == {
        "movie_id": movie_id,
        "rating": 6.3,
        "review_count": 3,
        "positive_ratio": 0.667,
    }
    assert movie["rating"] == 6.3
    assert movie["review_count"] == 3


def test_rating_without_reviews_is_null(client: TestClient, movie_id: int) -> None:
    rating = client.get(f"{MOVIES}/{movie_id}/rating").json()

    assert rating["rating"] is None
    assert rating["review_count"] == 0


def test_movie_list_sorted_by_rating(
    client: TestClient, movie_id: int, admin_headers: dict[str, str]
) -> None:
    other = client.post(
        MOVIES, json={"title": "마더", "release_date": "2009-05-28"}, headers=admin_headers
    ).json()
    client.post(
        MOVIES, json={"title": "괴물", "release_date": "2006-07-27"}, headers=admin_headers
    )  # 리뷰 없음
    post_review(client, movie_id, "별로였어요")  # 1.0
    post_review(client, other["id"], "정말 좋았어요")  # 9.0

    titles = [m["title"] for m in client.get(MOVIES, params={"sort": "rating"}).json()]

    assert titles == ["마더", "기생충", "괴물"]  # 평점 없는 영화는 맨 뒤


def test_latest_reviews_default_10(client: TestClient, movie_id: int) -> None:
    for i in range(12):
        post_review(client, movie_id, f"리뷰 번호 {i:02d}")

    latest = client.get(REVIEWS).json()

    assert len(latest) == 10
    assert latest[0]["content"] == "리뷰 번호 11"  # 최신순
    assert {"id", "movie_id", "created_at", "content", "sentiment"} <= latest[0].keys()


def test_movie_reviews_and_delete(client: TestClient, movie_id: int) -> None:
    review = post_review(client, movie_id, "좋은 영화였어요")

    assert len(client.get(f"{MOVIES}/{movie_id}/reviews").json()) == 1
    assert client.get(f"{REVIEWS}/{review['id']}").status_code == 200
    assert client.delete(f"{REVIEWS}/{review['id']}").status_code == 204
    assert client.get(f"{REVIEWS}/{review['id']}").status_code == 404


def test_other_users_review_cannot_be_deleted(client: TestClient, movie_id: int) -> None:
    review = post_review(client, movie_id, "좋은 영화였어요")
    other = auth_headers(client, "남계정")

    response = client.delete(f"{REVIEWS}/{review['id']}", headers=other)

    assert response.status_code == 403
    assert client.get(f"{REVIEWS}/{review['id']}").status_code == 200


def test_update_review_reruns_sentiment(client: TestClient, movie_id: int) -> None:
    review = post_review(client, movie_id, "시간이 아까웠어요")
    assert review["sentiment"]["label"] == "negative"

    response = client.patch(
        f"{REVIEWS}/{review['id']}", json={"content": "다시 보니 정말   좋았어요"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["content"] == "다시 보니 정말 좋았어요"  # 공백 정리
    assert body["sentiment"]["label"] == "positive"
    assert body["sentiment"]["score"] == 9.0
    assert body["created_at"] == review["created_at"]  # 작성 시각은 그대로
    assert client.get(f"{MOVIES}/{movie_id}/rating").json()["rating"] == 9.0  # 평점도 따라 바뀜


def test_other_users_review_cannot_be_updated(client: TestClient, movie_id: int) -> None:
    review = post_review(client, movie_id, "좋은 영화였어요")
    other = auth_headers(client, "남계정")

    response = client.patch(
        f"{REVIEWS}/{review['id']}", json={"content": "남이 고친 내용입니다"}, headers=other
    )

    assert response.status_code == 403
    assert client.get(f"{REVIEWS}/{review['id']}").json()["content"] == "좋은 영화였어요"


def test_update_review_validation(client: TestClient, movie_id: int) -> None:
    review = post_review(client, movie_id, "좋은 영화였어요")

    too_short = client.patch(f"{REVIEWS}/{review['id']}", json={"content": "짧음"})
    missing = client.patch(f"{REVIEWS}/999", json={"content": "없는 리뷰를 고칩니다"})

    assert too_short.status_code == 422
    assert missing.status_code == 404


def test_deleting_movie_deletes_its_reviews(
    client: TestClient, movie_id: int, admin_headers: dict[str, str]
) -> None:
    review = post_review(client, movie_id, "좋은 영화였어요")

    client.delete(f"{MOVIES}/{movie_id}", headers=admin_headers)

    assert client.get(f"{REVIEWS}/{review['id']}").status_code == 404
    assert client.get(REVIEWS).json() == []
