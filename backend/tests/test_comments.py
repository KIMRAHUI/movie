import pytest
from fastapi.testclient import TestClient

from backend.tests.conftest import ADMIN_NICKNAME
from backend.tests.helpers import auth_headers


@pytest.fixture
def me(client: TestClient) -> dict[str, str]:
    return auth_headers(client, "내계정")


@pytest.fixture
def other(client: TestClient) -> dict[str, str]:
    return auth_headers(client, "남계정")


def make_review(client: TestClient) -> int:
    admin = auth_headers(client, ADMIN_NICKNAME)
    movie = client.post("/api/v1/movies", json={"title": "기생충"}, headers=admin).json()
    review = client.post(
        "/api/v1/reviews",
        json={"movie_id": movie["id"], "content": "정말 재밌게 봤어요"},
    )
    return int(review.json()["id"])


def comment(
    client: TestClient,
    review_id: int,
    text: str,
    headers: dict[str, str],
    parent: int | None = None,
) -> dict[str, object]:
    response = client.post(
        f"/api/v1/reviews/{review_id}/comments",
        json={"content": text, "parent_id": parent},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    body: dict[str, object] = response.json()
    return body


def test_댓글을_달면_내가_쓴_것으로_표시된다(
    client: TestClient, me: dict[str, str], other: dict[str, str]
) -> None:
    review_id = make_review(client)
    created = comment(client, review_id, "저도 그렇게 생각해요", me)

    assert created["is_mine"] is True
    assert "owner_id" not in created
    other_view = client.get(f"/api/v1/reviews/{review_id}/comments", headers=other).json()
    assert other_view[0]["is_mine"] is False


def test_대댓글은_부모_아래로_묶여서_작성순으로_나온다(
    client: TestClient, me: dict[str, str], other: dict[str, str]
) -> None:
    review_id = make_review(client)
    parent = comment(client, review_id, "댓글", me)
    first = comment(client, review_id, "답글1", other, parent=int(str(parent["id"])))
    comment(client, review_id, "답글2", me, parent=int(str(parent["id"])))
    comment(client, review_id, "다른 댓글", other)

    tree = client.get(f"/api/v1/reviews/{review_id}/comments", headers=me).json()

    assert [c["content"] for c in tree] == ["댓글", "다른 댓글"]
    assert [r["content"] for r in tree[0]["replies"]] == ["답글1", "답글2"]
    assert [r["is_mine"] for r in tree[0]["replies"]] == [False, True]
    assert first["parent_id"] == parent["id"]


def test_대댓글에는_다시_대댓글을_달_수_없다(client: TestClient, me: dict[str, str]) -> None:
    review_id = make_review(client)
    parent = comment(client, review_id, "댓글", me)
    reply = comment(client, review_id, "답글", me, parent=int(str(parent["id"])))

    response = client.post(
        f"/api/v1/reviews/{review_id}/comments",
        json={"content": "답글의 답글", "parent_id": reply["id"]},
        headers=me,
    )

    assert response.status_code == 422


def test_다른_리뷰의_댓글을_부모로_지정하면_422(client: TestClient, me: dict[str, str]) -> None:
    review_id = make_review(client)
    other_review = client.post(
        "/api/v1/reviews",
        json={"movie_id": 1, "content": "두 번째 리뷰입니다"},
    ).json()["id"]
    parent = comment(client, review_id, "댓글", me)

    response = client.post(
        f"/api/v1/reviews/{other_review}/comments",
        json={"content": "답글", "parent_id": parent["id"]},
        headers=me,
    )

    assert response.status_code == 422


def test_내_댓글은_수정할_수_있다(client: TestClient, me: dict[str, str]) -> None:
    review_id = make_review(client)
    created = comment(client, review_id, "처음 내용", me)

    response = client.patch(
        f"/api/v1/comments/{created['id']}", json={"content": "고친 내용"}, headers=me
    )

    assert response.status_code == 200
    assert response.json()["content"] == "고친 내용"
    assert response.json()["updated_at"] is not None


def test_남의_댓글은_수정도_삭제도_403(
    client: TestClient, me: dict[str, str], other: dict[str, str]
) -> None:
    review_id = make_review(client)
    created = comment(client, review_id, "내 댓글", me)
    url = f"/api/v1/comments/{created['id']}"

    assert client.patch(url, json={"content": "탈취"}, headers=other).status_code == 403
    assert client.delete(url, headers=other).status_code == 403

    tree = client.get(f"/api/v1/reviews/{review_id}/comments", headers=me).json()
    assert tree[0]["content"] == "내 댓글"


def test_남의_대댓글도_내_댓글_주인이_지울_수_없다(
    client: TestClient, me: dict[str, str], other: dict[str, str]
) -> None:
    review_id = make_review(client)
    parent = comment(client, review_id, "내 댓글", me)
    reply = comment(client, review_id, "남의 답글", other, parent=int(str(parent["id"])))

    assert client.delete(f"/api/v1/comments/{reply['id']}", headers=me).status_code == 403
    assert client.delete(f"/api/v1/comments/{reply['id']}", headers=other).status_code == 204


def test_로그인하지_않으면_댓글_쓰기는_401(client: TestClient) -> None:
    review_id = make_review(client)
    client.headers.pop("Authorization")

    response = client.post(f"/api/v1/reviews/{review_id}/comments", json={"content": "안녕"})

    assert response.status_code == 401
    assert client.get(f"/api/v1/reviews/{review_id}/comments").status_code == 200


def test_답글이_없는_댓글은_완전히_지워진다(client: TestClient, me: dict[str, str]) -> None:
    review_id = make_review(client)
    created = comment(client, review_id, "댓글", me)

    assert client.delete(f"/api/v1/comments/{created['id']}", headers=me).status_code == 204

    assert client.get(f"/api/v1/reviews/{review_id}/comments", headers=me).json() == []


def test_답글이_달린_댓글은_삭제됨으로_남고_마지막_답글을_지우면_함께_사라진다(
    client: TestClient, me: dict[str, str], other: dict[str, str]
) -> None:
    review_id = make_review(client)
    parent = comment(client, review_id, "내 댓글", me)
    reply = comment(client, review_id, "남의 답글", other, parent=int(str(parent["id"])))

    client.delete(f"/api/v1/comments/{parent['id']}", headers=me)
    tree = client.get(f"/api/v1/reviews/{review_id}/comments", headers=me).json()

    assert tree[0]["is_deleted"] is True
    assert tree[0]["content"] == "삭제된 댓글입니다"
    assert tree[0]["author_name"] == ""
    assert tree[0]["is_mine"] is False
    assert [r["content"] for r in tree[0]["replies"]] == ["남의 답글"]
    # 삭제된 댓글은 고칠 수도, 다시 지울 수도 없고 답글도 달 수 없다
    assert (
        client.patch(
            f"/api/v1/comments/{parent['id']}", json={"content": "x"}, headers=me
        ).status_code
        == 404
    )
    assert client.delete(f"/api/v1/comments/{parent['id']}", headers=me).status_code == 404

    client.delete(f"/api/v1/comments/{reply['id']}", headers=other)
    assert client.get(f"/api/v1/reviews/{review_id}/comments", headers=me).json() == []


def test_리뷰를_지우면_댓글도_함께_지워진다(client: TestClient, me: dict[str, str]) -> None:
    review_id = make_review(client)
    parent = comment(client, review_id, "댓글", me)
    comment(client, review_id, "답글", me, parent=int(str(parent["id"])))

    assert client.delete(f"/api/v1/reviews/{review_id}").status_code == 204

    assert client.get(f"/api/v1/reviews/{review_id}/comments").status_code == 404


def test_영화별_리뷰_조회(client: TestClient, admin_headers: dict[str, str]) -> None:
    make_review(client)
    other_movie = client.post(
        "/api/v1/movies", json={"title": "인터스텔라"}, headers=admin_headers
    ).json()["id"]
    client.post(
        "/api/v1/reviews",
        json={"movie_id": other_movie, "content": "우주가 멋졌어요"},
    )

    reviews = client.get("/api/v1/reviews", params={"movie_id": other_movie}).json()

    assert [r["movie_title"] for r in reviews] == ["인터스텔라"]


def test_리뷰_목록은_댓글_수를_담고_댓글순으로_정렬할_수_있다(
    client: TestClient, me: dict[str, str], other: dict[str, str]
) -> None:
    first = make_review(client)
    second = int(
        client.post(
            "/api/v1/reviews",
            json={"movie_id": 1, "content": "두 번째 리뷰입니다"},
        ).json()["id"]
    )
    parent = comment(client, first, "댓글", me)
    comment(client, second, "댓글1", me)
    comment(client, second, "댓글2", me)
    comment(
        client, second, "답글", other, parent=int(str(comment(client, second, "부모", me)["id"]))
    )
    client.delete(f"/api/v1/comments/{parent['id']}", headers=me)  # 삭제된 댓글은 세지 않는다

    latest = client.get("/api/v1/reviews", params={"movie_id": 1}).json()
    by_comments = client.get("/api/v1/reviews", params={"movie_id": 1, "sort": "comments"}).json()

    assert [r["id"] for r in latest] == [second, first]
    assert {r["id"]: r["comment_count"] for r in latest} == {first: 0, second: 4}
    assert [r["id"] for r in by_comments] == [second, first]


def test_댓글순에서_댓글이_없으면_최신순으로_정렬된다(
    client: TestClient, me: dict[str, str]
) -> None:
    first = make_review(client)
    second = int(
        client.post(
            "/api/v1/reviews",
            json={"movie_id": 1, "content": "두 번째 리뷰입니다"},
        ).json()["id"]
    )
    comment(client, first, "댓글", me)

    ids = [r["id"] for r in client.get("/api/v1/reviews", params={"sort": "comments"}).json()]

    assert ids == [first, second]


def test_리뷰_목록은_전체_개수를_헤더로_알려_주고_페이지를_넘긴다(client: TestClient) -> None:
    make_review(client)
    for number in range(6):
        client.post(
            "/api/v1/reviews",
            json={"movie_id": 1, "content": f"{number}번째 리뷰 내용입니다"},
        )

    page1 = client.get("/api/v1/reviews", params={"movie_id": 1, "limit": 5})
    page2 = client.get("/api/v1/reviews", params={"movie_id": 1, "limit": 5, "skip": 5})

    assert page1.headers["X-Total-Count"] == "7"
    assert (len(page1.json()), len(page2.json())) == (5, 2)
