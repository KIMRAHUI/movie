"""영화 상세 화면: 리뷰 아래 댓글·대댓글, 내가 쓴 댓글에만 수정·삭제 버튼."""

from streamlit.testing.v1 import AppTest

from frontend.api import CineMoodApi
from frontend.tests.conftest import ApiFactory, attach


def open_detail(api: CineMoodApi, movie_id: int) -> AppTest:
    app = AppTest.from_string(
        f"from frontend.views import movie_detail\nmovie_detail.render({movie_id})"
    )
    attach(app, api)
    return app.run()


def setup_review(admin_api: CineMoodApi, api: CineMoodApi) -> tuple[int, int]:
    movie = admin_api.create_movie({"title": "기생충", "release_date": "2019-05-30"})
    review = api.create_review(movie["id"], "반전이 대단한 영화였어요")
    return movie["id"], review["id"]


def open_comments(app: AppTest, review_id: int) -> AppTest:
    """'댓글 N개' 버튼을 눌러 댓글 목록을 펼친다 (처음에는 접혀 있다)."""
    app.button(key=f"toggle_{review_id}").click()
    return app.run()


def popover_labels(app: AppTest) -> list[str]:
    return sorted(str(popover.proto.popover.label) for popover in app.get("popover"))


def test_detail_shows_movie_info_and_reviews(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    movie_id, _ = setup_review(admin_api, api)

    app = open_detail(api, movie_id)

    assert not app.exception
    assert [h.value for h in app.subheader][0] == "기생충"
    assert [s.value for s in app.subheader] == ["기생충", "리뷰 1개", "리뷰 쓰기"]
    assert any("반전이 대단한 영화였어요" in md.value for md in app.markdown)


def test_comment_and_reply_are_shown_nested_and_replies_have_no_reply_button(
    admin_api: CineMoodApi,
    api: CineMoodApi,
) -> None:
    movie_id, review_id = setup_review(admin_api, api)
    parent = api.create_comment(review_id, "저도 봤어요")
    api.create_comment(review_id, "저도요", parent["id"])

    app = open_detail(api, movie_id)

    assert [b.label for b in app.button if b.key == f"toggle_{review_id}"] == ["댓글 2개"]
    assert "저도 봤어요" not in [md.value for md in app.markdown]  # 처음에는 접혀 있다

    app = open_comments(app, review_id)

    assert not app.exception
    texts = [md.value for md in app.markdown]
    assert "저도 봤어요" in texts
    assert "저도요" in texts
    # 둘 다 내가 쓴 댓글이라 '수정'은 둘 다 있지만 '답글'은 최상위 댓글에만 하나 있다.
    # '댓글 쓰기'와 (내가 쓴 리뷰의) '수정'·'삭제'는 리뷰 줄에 하나씩 있다.
    assert popover_labels(app) == ["답글", "댓글 쓰기", "삭제", "수정", "수정", "수정"]


def test_only_my_comments_have_edit_and_delete(
    admin_api: CineMoodApi, api: CineMoodApi, make_api: ApiFactory
) -> None:
    movie_id, review_id = setup_review(admin_api, api)
    other = make_api("남계정")
    mine = api.create_comment(review_id, "내 댓글")
    theirs = other.create_comment(review_id, "남의 댓글")

    app = open_comments(open_detail(api, movie_id), review_id)

    delete_keys = [b.key for b in app.button if b.key and b.key.startswith("del_")]
    assert delete_keys == [f"del_{mine['id']}"]
    assert f"del_{theirs['id']}" not in delete_keys
    assert popover_labels(app) == ["답글", "답글", "댓글 쓰기", "삭제", "수정", "수정", "신고"]


def test_delete_button_removes_my_comment(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    movie_id, review_id = setup_review(admin_api, api)
    mine = api.create_comment(review_id, "지울 댓글")
    app = open_comments(open_detail(api, movie_id), review_id)

    app.button(key=f"del_{mine['id']}").click()
    app.run()

    assert not app.exception
    assert api.list_comments(review_id) == []


def test_writing_a_comment_posts_it_under_my_nickname(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    movie_id, review_id = setup_review(admin_api, api)
    app = open_detail(api, movie_id)

    app.text_area(key=f"nc_c_{review_id}").input("새 댓글")
    next(b for b in app.button if b.label == "댓글 등록").click()
    app.run()

    assert not app.exception
    comments = api.list_comments(review_id)
    assert [(c["author_name"], c["content"]) for c in comments] == [("테스터", "새 댓글")]
    # 방금 쓴 댓글이 바로 보이도록 목록이 펼쳐진다
    assert "새 댓글" in [md.value for md in app.markdown]


def test_deleted_parent_shows_placeholder_and_keeps_replies(
    admin_api: CineMoodApi, api: CineMoodApi, make_api: ApiFactory
) -> None:
    movie_id, review_id = setup_review(admin_api, api)
    parent = api.create_comment(review_id, "곧 지울 댓글")
    make_api("남계정").create_comment(review_id, "남긴 답글", parent["id"])
    api.delete_comment(parent["id"])

    app = open_comments(open_detail(api, movie_id), review_id)

    assert not app.exception
    assert "삭제된 댓글입니다" in [c.value for c in app.caption]
    assert "남긴 답글" in [md.value for md in app.markdown]


def test_review_form_on_detail_page_posts_to_this_movie(
    admin_api: CineMoodApi,
    api: CineMoodApi,
) -> None:
    movie_id, _ = setup_review(admin_api, api)
    app = open_detail(api, movie_id)

    app.text_area(key="dr_content").input("끝까지 몰입해서 봤어요 최고예요")
    next(b for b in app.button if b.label == "리뷰 등록").click()
    app.run()

    assert not app.exception
    reviews = api.list_reviews(movie_id=movie_id)
    assert [r["author_name"] for r in reviews] == ["테스터", "테스터"]
    assert not app.success  # 결과는 리뷰 줄에 표시되므로 별도 안내 박스는 없다
    assert [s.value for s in app.subheader] == ["기생충", "리뷰 2개", "리뷰 쓰기"]


def test_review_form_rejects_too_short_content(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    movie_id, _ = setup_review(admin_api, api)
    app = open_detail(api, movie_id)

    app.text_area(key="dr_content").input("짧")
    next(b for b in app.button if b.label == "리뷰 등록").click()
    app.run()

    assert any("5자 이상" in error.value for error in app.error)
    assert len(api.list_reviews(movie_id=movie_id)) == 1


def test_trailer_is_looked_up_only_for_tmdb_movies(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    imported = admin_api.import_tmdb(496243)
    manual = admin_api.create_movie({"title": "직접 등록"})

    assert api.get_trailer(imported["id"]) == "https://www.youtube.com/watch?v=abc123"
    assert api.get_trailer(manual["id"]) is None
    assert api.get_trailer(9999) is None  # 실패해도 예외 없이 없는 것으로 친다
    assert not open_detail(api, imported["id"]).exception


def test_empty_reviews_show_one_caption_and_no_count_header(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    movie = admin_api.create_movie({"title": "리뷰 없는 영화"})

    app = open_detail(api, movie["id"])

    assert [s.value for s in app.subheader] == ["리뷰 없는 영화", "리뷰 쓰기"]
    assert ":blue-background[아직 리뷰가 없어요. 첫 리뷰를 남겨 보세요.]" in [
        c.value for c in app.caption
    ]
    assert not app.info


def test_replies_are_grouped_under_their_comment_and_collapse_after_three(
    admin_api: CineMoodApi,
    api: CineMoodApi,
) -> None:
    movie_id, review_id = setup_review(admin_api, api)
    first = api.create_comment(review_id, "첫 댓글")
    second = api.create_comment(review_id, "둘째 댓글")
    for number in range(5):
        api.create_comment(review_id, f"첫 댓글 답글 {number}", first["id"])
    api.create_comment(review_id, "둘째 댓글 답글", second["id"])

    app = open_comments(open_detail(api, movie_id), review_id)

    texts = [md.value for md in app.markdown]
    assert [t for t in texts if t.startswith("첫 댓글 답글")] == [
        "첫 댓글 답글 0",
        "첫 댓글 답글 1",
        "첫 댓글 답글 2",
    ]
    assert "둘째 댓글 답글" in texts  # 다른 댓글의 답글은 따로 센다
    more = app.button(key=f"shown_replies_{first['id']}_more")
    assert more.label == "답글 2개 더보기"

    more.click()
    app.run()

    texts = [md.value for md in app.markdown]
    assert len([t for t in texts if t.startswith("첫 댓글 답글")]) == 5
    assert f"shown_replies_{first['id']}_more" not in [b.key for b in app.button]


def test_comments_collapse_after_five_with_more_button(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    movie_id, review_id = setup_review(admin_api, api)
    for number in range(7):
        api.create_comment(review_id, f"댓글 {number}")

    app = open_comments(open_detail(api, movie_id), review_id)

    shown = [md.value for md in app.markdown if md.value.startswith("댓글 ")]
    assert shown == [f"댓글 {n}" for n in range(5)]
    assert app.button(key=f"shown_comments_{review_id}_more").label == "댓글 2개 더보기"


def test_new_reply_is_posted_under_its_parent(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    movie_id, review_id = setup_review(admin_api, api)
    parent = api.create_comment(review_id, "부모 댓글")
    app = open_comments(open_detail(api, movie_id), review_id)

    app.text_area(key=f"reply_{parent['id']}_c").input("부모에게 답글")
    next(b for b in app.button if b.label == "답글 등록").click()
    app.run()

    assert not app.exception
    tree = api.list_comments(review_id)
    assert [r["content"] for r in tree[0]["replies"]] == ["부모에게 답글"]
    assert "부모에게 답글" in [md.value for md in app.markdown]


def test_long_overview_toggles_between_more_and_fold(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    overview = "아주 긴 줄거리 " * 30
    movie = admin_api.create_movie({"title": "긴 영화", "overview": overview})
    app = open_detail(api, movie["id"])

    # 잘라 보이는 건 CSS(line-clamp)가 하고, 글 전체는 화면에 실려 있다
    assert overview.strip() in [md.value.strip() for md in app.markdown]
    more = app.button(key=f"overview_more_{movie['id']}")
    assert more.label == "더보기"

    more.click()
    app.run()

    assert overview.strip() in [md.value.strip() for md in app.markdown]
    assert app.button(key=f"overview_more_{movie['id']}").label == "접기"

    app.button(key=f"overview_more_{movie['id']}").click()
    app.run()

    assert app.button(key=f"overview_more_{movie['id']}").label == "더보기"


def test_short_overview_has_no_more_button(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    movie = admin_api.create_movie({"title": "짧은 영화", "overview": "짧은 줄거리"})

    app = open_detail(api, movie["id"])

    assert f"overview_more_{movie['id']}" not in [b.key for b in app.button]


def test_rating_and_review_count_are_badges(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    movie_id, _ = setup_review(admin_api, api)

    app = open_detail(api, movie_id)

    badges = [md.value for md in app.markdown if "-badge[" in md.value]
    assert any("리뷰 온도 10°" in badge for badge in badges)  # 가짜 모델은 "재밌게"를 부정으로 본다
    assert any("리뷰 1개" in badge for badge in badges)


def add_reviews(api: CineMoodApi, movie_id: int, count: int) -> list[int]:
    return [
        api.create_review(movie_id, f"{number}번째 리뷰 내용입니다")["id"]
        for number in range(count)
    ]


def review_texts(app: AppTest) -> list[str]:
    return [md.value for md in app.markdown if md.value.endswith("번째 리뷰 내용입니다")]


def test_reviews_are_paged_five_at_a_time_newest_first(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    movie = admin_api.create_movie({"title": "리뷰 많은 영화"})
    add_reviews(api, movie["id"], 7)

    app = open_detail(api, movie["id"])

    assert review_texts(app) == [f"{n}번째 리뷰 내용입니다" for n in (6, 5, 4, 3, 2)]
    assert [s.value for s in app.subheader][1] == "리뷰 7개"
    page_buttons = [b.label for b in app.button if b.key and b.key.startswith("rp_")]
    assert [label for label in page_buttons if label.isdigit()] == ["1", "2"]

    app.button(key="rp_2").click()
    app.run()

    assert review_texts(app) == ["1번째 리뷰 내용입니다", "0번째 리뷰 내용입니다"]
    assert app.button(key="rp_next").disabled
    assert not app.button(key="rp_prev").disabled


def test_no_pager_when_reviews_fit_on_one_page(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    movie = admin_api.create_movie({"title": "리뷰 적은 영화"})
    add_reviews(api, movie["id"], 5)

    app = open_detail(api, movie["id"])

    assert not [b for b in app.button if b.key and b.key.startswith("rp_")]


def test_sort_by_comments_puts_most_commented_review_first_and_resets_page(
    admin_api: CineMoodApi,
    api: CineMoodApi,
) -> None:
    movie = admin_api.create_movie({"title": "정렬 영화"})
    ids = add_reviews(api, movie["id"], 7)
    api.create_comment(ids[0], "가장 오래된 리뷰에 댓글")  # 0번째 리뷰만 댓글 있음
    app = open_detail(api, movie["id"])
    app.button(key="rp_2").click()
    app.run()

    app.radio(key="review_sort").set_value("댓글순")
    app.run()

    assert review_texts(app)[0] == "0번째 리뷰 내용입니다"  # 댓글 있는 리뷰가 첫 페이지 맨 위로
    assert app.button(key="rp_1").proto.type == "primary"  # 정렬을 바꾸면 1페이지로 돌아간다


def test_posting_a_review_returns_to_newest_first_page_one(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    movie = admin_api.create_movie({"title": "작성 영화"})
    add_reviews(api, movie["id"], 7)
    app = open_detail(api, movie["id"])
    app.button(key="rp_2").click()
    app.run()

    app.text_area(key="dr_content").input("방금 쓴 새로운 리뷰입니다")
    next(b for b in app.button if b.label == "리뷰 등록").click()
    app.run()

    assert not app.exception
    assert app.radio(key="review_sort").value == "최신순"
    assert [s.value for s in app.subheader][1] == "리뷰 8개"
    assert "방금 쓴 새로운 리뷰입니다" in [md.value for md in app.markdown]


def test_similar_movies_row_shows_close_movies_and_opens_their_detail(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    base = admin_api.create_movie({"title": "기준 영화", "genres": ["SF", "모험"]})
    close = admin_api.create_movie({"title": "비슷한 영화", "genres": ["SF", "모험"]})
    admin_api.create_movie({"title": "상관없는 영화", "genres": ["로맨스"]})

    app = open_detail(api, base["id"])

    assert any(md.value.startswith("**비슷한 영화**") for md in app.markdown)
    assert f"similar_{close['id']}" in [b.key for b in app.button]
    assert "**상관없는 영화**" not in [md.value for md in app.markdown]


def test_no_similar_row_when_nothing_is_close(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    only = admin_api.create_movie({"title": "혼자인 영화", "genres": ["SF"]})

    app = open_detail(api, only["id"])

    assert not any(md.value.startswith("**비슷한 영화**") for md in app.markdown)


def test_anonymous_visitor_sees_login_notices_instead_of_forms(
    admin_api: CineMoodApi, api: CineMoodApi, anonymous_api: CineMoodApi
) -> None:
    movie_id, review_id = setup_review(admin_api, api)

    app = open_comments(open_detail(anonymous_api, movie_id), review_id)

    assert not app.exception
    assert "dr_content" not in [t.key for t in app.text_area]  # 리뷰 폼이 없다
    captions = [c.value for c in app.caption]
    assert any("리뷰는 로그인한 사람만" in text for text in captions)
    assert not [b for b in app.button if b.label == "리뷰 등록"]
    assert "신고" not in popover_labels(app)  # 신고는 로그인해야 한다


def test_other_peoples_comment_can_be_reported_and_marked_reported(
    admin_api: CineMoodApi, api: CineMoodApi, make_api: ApiFactory
) -> None:
    movie_id, review_id = setup_review(admin_api, api)
    theirs = make_api("남계정").create_comment(review_id, "문제 있는 댓글")
    app = open_comments(open_detail(api, movie_id), review_id)

    app.button(key=f"report_{theirs['id']}").click()
    app.run()

    assert not app.exception
    assert api.list_comments(review_id)[0]["reported_by_me"] is True
    assert ":material/flag: 신고함" in [c.value for c in app.caption]
    assert f"report_{theirs['id']}" not in [b.key for b in app.button]


def test_comment_removed_by_reports_shows_notice_text_and_keeps_reply(
    admin_api: CineMoodApi, api: CineMoodApi, make_api: ApiFactory
) -> None:
    movie_id, review_id = setup_review(admin_api, api)
    parent = make_api("남계정").create_comment(review_id, "문제 댓글")
    api.create_comment(review_id, "남은 답글", parent["id"])
    for number in range(3):
        make_api(f"신고자{number}").report_comment(parent["id"])

    app = open_comments(open_detail(api, movie_id), review_id)

    assert not app.exception
    assert "신고로 삭제된 댓글입니다" in [c.value for c in app.caption]
    assert "남은 답글" in [md.value for md in app.markdown]


def test_only_my_review_has_delete_button_and_it_removes_the_review(
    admin_api: CineMoodApi, api: CineMoodApi, make_api: ApiFactory
) -> None:
    movie_id, review_id = setup_review(admin_api, api)
    other = make_api("남계정")
    other_review = other.create_review(movie_id, "남이 쓴 리뷰예요 정말 좋아요")

    app = open_detail(api, movie_id)

    delete_keys = [b.key for b in app.button if str(b.key).startswith("review_del_")]
    assert delete_keys == [f"review_del_{review_id}"]  # 남의 리뷰에는 삭제 버튼이 없다
    assert f"review_del_{other_review['id']}" not in delete_keys

    next(b for b in app.button if b.key == f"review_del_{review_id}").click()
    app.run()

    assert not app.exception
    assert [r["id"] for r in api.list_reviews(movie_id=movie_id)] == [other_review["id"]]


def test_only_my_review_has_edit_form_and_saving_reruns_sentiment(
    admin_api: CineMoodApi, api: CineMoodApi, make_api: ApiFactory
) -> None:
    movie_id, review_id = setup_review(admin_api, api)
    other = make_api("남계정")
    other_review = other.create_review(movie_id, "남이 쓴 리뷰예요 정말 좋아요")

    app = open_detail(api, movie_id)

    edit_keys = [t.key for t in app.text_area if str(t.key).startswith("review_edit_")]
    assert edit_keys == [f"review_edit_{review_id}_c"]  # 남의 리뷰에는 수정 폼이 없다
    assert f"review_edit_{other_review['id']}_c" not in edit_keys

    app.text_area(key=f"review_edit_{review_id}_c").input("다시 보니 내용이 많이 바뀌었어요")
    next(b for b in app.button if b.label == "저장" and b.key and "review_edit" in b.key).click()
    app.run()

    assert not app.exception
    mine = next(r for r in api.list_reviews(movie_id=movie_id) if r["id"] == review_id)
    assert mine["content"] == "다시 보니 내용이 많이 바뀌었어요"


def test_anonymous_visitor_has_no_review_edit_form(
    admin_api: CineMoodApi, api: CineMoodApi, anonymous_api: CineMoodApi
) -> None:
    movie_id, _ = setup_review(admin_api, api)

    app = open_detail(anonymous_api, movie_id)

    assert not [t for t in app.text_area if str(t.key).startswith("review_edit_")]


def test_anonymous_visitor_has_no_review_delete_button(
    admin_api: CineMoodApi, api: CineMoodApi, anonymous_api: CineMoodApi
) -> None:
    movie_id, _ = setup_review(admin_api, api)

    app = open_detail(anonymous_api, movie_id)

    assert "삭제" not in popover_labels(app)


def test_movie_delete_button_is_visible_only_for_admin_and_deletes_movie(
    admin_api: CineMoodApi, api: CineMoodApi, anonymous_api: CineMoodApi
) -> None:
    movie = admin_api.create_movie({"title": "지울 영화"})

    assert "영화 삭제" not in popover_labels(open_detail(anonymous_api, movie["id"]))
    assert "영화 삭제" not in popover_labels(open_detail(api, movie["id"]))

    app = open_detail(admin_api, movie["id"])
    assert "영화 삭제" in popover_labels(app)

    app.button(key=f"movie_del_{movie['id']}").click()
    app.run()

    assert not app.exception
    assert admin_api.list_movies() == []


def test_removed_review_shows_notice_without_comments_or_edit(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    movie_id, review_id = setup_review(admin_api, api)
    admin_api.remove_review(review_id)

    app = open_detail(api, movie_id)

    assert not app.exception
    assert any("신고로 삭제된 리뷰입니다." in md.value for md in app.markdown)
    assert not any("반전이 대단한" in md.value for md in app.markdown)
    assert not any(button.key == f"toggle_{review_id}" for button in app.button)
    assert not [t for t in app.text_area if str(t.key).startswith("review_edit_")]
    assert any(button.key == f"review_del_{review_id}" for button in app.button)


def test_watchlist_toggle_button_works_only_for_logged_in_users(
    admin_api: CineMoodApi, api: CineMoodApi, anonymous_api: CineMoodApi
) -> None:
    movie = admin_api.create_movie({"title": "보고싶은 영화"})

    anon_app = open_detail(anonymous_api, movie["id"])
    assert f"watchlist_toggle_{movie['id']}" not in [b.key for b in anon_app.button]

    app = open_detail(api, movie["id"])
    toggle = app.button(key=f"watchlist_toggle_{movie['id']}")
    assert toggle.label == "담기"

    toggle.click()
    app.run()

    assert not app.exception
    assert [m["id"] for m in api.list_watchlist()] == [movie["id"]]
    assert app.button(key=f"watchlist_toggle_{movie['id']}").label == "담기 취소"

    app.button(key=f"watchlist_toggle_{movie['id']}").click()
    app.run()

    assert not app.exception
    assert api.list_watchlist() == []
    assert app.button(key=f"watchlist_toggle_{movie['id']}").label == "담기"
