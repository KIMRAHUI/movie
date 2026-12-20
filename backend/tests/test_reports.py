from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.tests.helpers import auth_headers

Headers = dict[str, str]


@pytest.fixture
def writer(client: TestClient) -> Headers:
    return auth_headers(client, "작성자")


def make_comment(client: TestClient, headers: Headers, parent: int | None = None) -> int:
    review_id = client.get("/api/v1/reviews").json()[0]["id"]
    response = client.post(
        f"/api/v1/reviews/{review_id}/comments",
        json={"content": "신고 대상 댓글", "parent_id": parent},
        headers=headers,
    )
    return int(response.json()["id"])


@pytest.fixture
def review_ready(client: TestClient, admin_headers: dict[str, str]) -> None:
    movie = client.post("/api/v1/movies", json={"title": "기생충"}, headers=admin_headers).json()
    client.post("/api/v1/reviews", json={"movie_id": movie["id"], "content": "정말 재밌게 봤어요"})


def report(client: TestClient, comment_id: int, headers: Headers) -> Any:
    return client.post(f"/api/v1/comments/{comment_id}/report", headers=headers)


def tree(client: TestClient, headers: Headers | None = None) -> list[dict[str, object]]:
    review_id = client.get("/api/v1/reviews").json()[0]["id"]
    body: list[dict[str, object]] = client.get(
        f"/api/v1/reviews/{review_id}/comments", headers=headers or {}
    ).json()
    return body


def test_신고는_로그인해야_한다(client: TestClient, review_ready: None, writer: Headers) -> None:
    comment_id = make_comment(client, writer)
    client.headers.pop("Authorization")

    assert client.post(f"/api/v1/comments/{comment_id}/report").status_code == 401


def test_내_댓글은_신고할_수_없다(client: TestClient, review_ready: None, writer: Headers) -> None:
    comment_id = make_comment(client, writer)

    assert report(client, comment_id, writer).status_code == 403


def test_같은_사람이_같은_댓글을_두_번_신고하면_409(
    client: TestClient, review_ready: None, writer: Headers
) -> None:
    comment_id = make_comment(client, writer)
    reporter = auth_headers(client, "신고자1")

    first = report(client, comment_id, reporter)
    second = report(client, comment_id, reporter)

    assert first.status_code == 200
    assert first.json() == {"report_count": 1, "removed": False}
    assert second.status_code == 409
    assert tree(client, reporter)[0]["reported_by_me"] is True
    assert tree(client, writer)[0]["reported_by_me"] is False


def test_서로_다른_세_명이_신고하면_신고로_삭제된다(
    client: TestClient, review_ready: None, writer: Headers
) -> None:
    comment_id = make_comment(client, writer)

    results = [report(client, comment_id, auth_headers(client, f"신고자{n}")) for n in range(3)]

    assert [r.json()["removed"] for r in results] == [False, False, True]
    shown = tree(client, writer)[0]
    assert shown["content"] == "신고로 삭제된 댓글입니다"
    assert shown["is_deleted"] is True
    assert shown["removed_by_report"] is True
    assert shown["author_name"] == ""
    assert shown["is_mine"] is False


def test_신고로_삭제되어도_답글은_남는다(
    client: TestClient, review_ready: None, writer: Headers
) -> None:
    parent = make_comment(client, writer)
    friend = auth_headers(client, "친구")
    make_comment(client, friend, parent=parent)

    for n in range(3):
        report(client, parent, auth_headers(client, f"신고자{n}"))

    shown = tree(client)[0]
    assert shown["content"] == "신고로 삭제된 댓글입니다"
    replies: list[dict[str, object]] = shown["replies"]  # type: ignore[assignment]
    assert [r["content"] for r in replies] == ["신고 대상 댓글"]
    assert replies[0]["is_deleted"] is False


def test_신고로_삭제된_댓글은_다시_신고하거나_고칠_수_없다(
    client: TestClient, review_ready: None, writer: Headers
) -> None:
    comment_id = make_comment(client, writer)
    for n in range(3):
        report(client, comment_id, auth_headers(client, f"신고자{n}"))

    assert report(client, comment_id, auth_headers(client, "신고자9")).status_code == 404
    assert (
        client.patch(
            f"/api/v1/comments/{comment_id}", json={"content": "수정"}, headers=writer
        ).status_code
        == 404
    )


def test_내가_지운_댓글은_신고로_삭제됨과_구분된다(
    client: TestClient, review_ready: None, writer: Headers
) -> None:
    parent = make_comment(client, writer)
    make_comment(client, auth_headers(client, "친구"), parent=parent)
    client.delete(f"/api/v1/comments/{parent}", headers=writer)

    shown = tree(client)[0]

    assert shown["content"] == "삭제된 댓글입니다"
    assert shown["removed_by_report"] is False
