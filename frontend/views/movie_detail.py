"""영화 상세 화면: 영화 정보, 리뷰 온도, 리뷰 목록, 리뷰별 댓글·대댓글.

내가 쓴 댓글(백엔드가 is_mine으로 알려 준다)에만 수정·삭제 버튼을, 남의 댓글에는 신고 버튼을
보여 준다. 화면에서 숨기는 것과 별개로 백엔드도 남의 댓글 수정·삭제는 403으로 막는다.
리뷰·댓글 쓰기는 로그인한 사용자만 할 수 있고, 로그인하지 않았으면 안내 문구가 나온다.
"""

import streamlit as st

from frontend import auth
from frontend.api import ApiError, Comment, Movie, Review
from frontend.format import (
    escape_markdown,
    format_datetime,
    format_sentiment,
    format_temperature,
    format_year,
)
from frontend.placeholder import POSTER_PLACEHOLDER
from frontend.session import get_api
from frontend.styles import CARD_CSS
from frontend.views import reviews

# 상세 화면은 주소(?movie=ID)에 담는다. 사이드바 메뉴를 누르면 주소가 비워져 목록으로 돌아온다
DETAIL_PARAM = "movie"
COMMENT_MAX = 500
REVIEW_MAX = 1000  # 백엔드의 리뷰 길이 제한과 같은 값
REMOVED_NOTICE = "신고로 삭제된 리뷰입니다."
COMMENTS_PAGE = 5  # 댓글은 처음에 이만큼만 보이고, '더보기'를 누를 때마다 이만큼씩 늘어난다
SHOW_ALL = 10**6
REPORT_LIMIT = 3  # 백엔드의 신고 삭제 기준과 같은 값 (안내 문구용)
REPLIES_PAGE = 3  # 답글도 마찬가지 (댓글마다 따로 센다)

DETAIL_CSS = """
<style>
  /* 상세 화면은 내용 폭을 제한하고 가운데에 놓는다 (정보도 리뷰도 같은 좌우 여백) */
  [data-testid="stMainBlockContainer"] {
    max-width: 1400px; margin-left: auto; margin-right: auto;
  }
  /* 비슷한 영화 줄: 좌우로 스크롤되지만 스크롤바는 숨긴다 */
  .st-key-row_similar { scrollbar-width: none; }
  .st-key-row_similar::-webkit-scrollbar { display: none; }
  /* 리뷰 정렬 라디오는 오른쪽 끝에 붙인다 */
  .st-key-review_sort { display: flex; justify-content: flex-end; }
  /* 답글 묶음: 왼쪽 세로줄과 들여쓰기로 댓글보다 한 단계 아래임을 보여 준다 */
  [class*="st-key-overview_clamp_"] [data-testid="stMarkdownContainer"] p {
    display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden;
  }
  [class*="st-key-overview_toggle_box_"] { margin-top: -0.7rem; }
  [class*="st-key-replies_"] {
    margin-left: 1.2rem; padding-left: 1rem; border-left: 2px solid rgba(128, 128, 128, 0.35);
  }
</style>
<script>
  // 줄거리가 3줄 안에 다 들어가 잘리지 않았다면 '더보기' 버튼을 숨긴다.
  // 펼친 상태의 '접기' 버튼은 그대로 둔다.
  if (!window.__overviewToggleInstalled) {
    window.__overviewToggleInstalled = true;
    const sync = () => {
      document.querySelectorAll('[class*="st-key-overview_toggle_box_"]').forEach((box) => {
        const id = box.className.match(/st-key-overview_toggle_box_(\\d+)/);
        if (!id) return;
        const clamp = document.querySelector(`.st-key-overview_clamp_${id[1]} p`);
        if (!clamp) { box.style.display = ""; return; }  // 펼친 상태: 접기 버튼
        box.style.display = clamp.scrollHeight > clamp.clientHeight + 1 ? "" : "none";
      });
    };
    new MutationObserver(sync).observe(document.body, { childList: true, subtree: true });
    window.addEventListener("resize", sync);
    sync();
  }
</script>
"""


DETAIL_CSS = DETAIL_CSS.replace("</style>", CARD_CSS + "</style>", 1)

SCROLL_TOP_FLAG = "detail_scroll_top"
SCROLL_TOP_HTML = """
<script>
  // 상세 화면에 들어올 때 한 번만 맨 위로 올린다.
  // (목록에서 아래쪽 카드를 누르면 상세가 바닥부터 보이는 문제)
  setTimeout(() => {
    const main = document.querySelector('[data-testid="stMain"]');
    if (main) main.scrollTo({ top: 0 });
    window.scrollTo({ top: 0 });
  }, 60);
</script>
"""


def open_detail(movie_id: int) -> None:
    st.query_params[DETAIL_PARAM] = str(movie_id)
    st.session_state[SCROLL_TOP_FLAG] = True


def close_detail() -> None:
    st.query_params.pop(DETAIL_PARAM, None)


def current_movie_id() -> int | None:
    """주소에 상세 보기 중인 영화 id가 있으면 돌려준다. 숫자가 아니면 없는 것으로 친다."""
    raw = st.query_params.get(DETAIL_PARAM)
    return int(raw) if raw and raw.isdigit() else None


def run_action(action: str, call: object) -> bool:
    """API 호출 하나를 실행하고 실패하면 오류를 보여 준다. 성공하면 True."""
    assert callable(call)
    try:
        call()
    except ApiError as exc:
        st.error(f"{action} 실패: {auth.error_text(exc)}")
        return False
    return True


def update_comment(comment_id: int, content: str) -> bool:
    return run_action("댓글 수정", lambda: get_api().update_comment(comment_id, content))


def delete_comment(comment_id: int) -> bool:
    return run_action("댓글 삭제", lambda: get_api().delete_comment(comment_id))


def open_key(review_id: int) -> str:
    return f"comments_open_{review_id}"


POPOVER_NONCE = "popover_nonce"


def popover_key(name: str, target_id: int) -> str:
    """팝오버 key. 등록·저장에 성공하면 nonce가 올라 key가 바뀌고, 팝오버는 닫힌 채 나온다."""
    return f"{name}_{target_id}_{st.session_state.get(POPOVER_NONCE, 0)}"


def close_popovers() -> None:
    st.session_state[POPOVER_NONCE] = st.session_state.get(POPOVER_NONCE, 0) + 1


def toggle_comments(review_id: int) -> None:
    st.session_state[open_key(review_id)] = not st.session_state.get(open_key(review_id), False)


def submit_comment(review_id: int, content: str, parent_id: int | None) -> None:
    if not content.strip():
        st.error("내용을 입력해 주세요.")
        return
    if run_action(
        "댓글 등록",
        lambda: get_api().create_comment(review_id, content.strip(), parent_id),
    ):
        # 방금 쓴 댓글이 바로 보이게 목록을 펼치고, 더보기로 가려진 부분도 모두 보여 준다
        st.session_state[open_key(review_id)] = True
        if parent_id is None:
            st.session_state[more_key("comments", review_id)] = SHOW_ALL
        else:
            st.session_state[more_key("replies", parent_id)] = SHOW_ALL
        close_popovers()
        st.rerun()


def render_reply_form(review_id: int, parent: Comment) -> None:
    with st.popover(
        "답글",
        icon=":material/subdirectory_arrow_right:",
        type="tertiary",
        key=popover_key("reply_pop", parent["id"]),
    ):
        if auth.current_user() is None:
            auth.login_notice("답글은 로그인한 사람만 쓸 수 있어요.")
            return
        key = f"reply_{parent['id']}"
        with st.form(key, clear_on_submit=True):
            content = st.text_area("답글", max_chars=COMMENT_MAX, key=f"{key}_c")
            submitted = st.form_submit_button("답글 등록")
        if submitted:
            submit_comment(review_id, content, parent["id"])


def render_edit_form(comment: Comment) -> None:
    with st.popover(
        "수정",
        icon=":material/edit:",
        type="tertiary",
        key=popover_key("edit_pop", comment["id"]),
    ):
        key = f"edit_{comment['id']}"
        with st.form(key):
            content = st.text_area(
                "내용", value=comment["content"], max_chars=COMMENT_MAX, key=f"{key}_c"
            )
            submitted = st.form_submit_button("저장")
        if submitted and content.strip() and update_comment(comment["id"], content.strip()):
            close_popovers()
            st.rerun()


def report_comment(comment_id: int) -> None:
    try:
        result = get_api().report_comment(comment_id)
    except ApiError as exc:
        st.error(f"댓글 신고 실패: {auth.error_text(exc)}")
        return
    if result["removed"]:
        st.toast("신고가 쌓여서 이 댓글이 삭제 처리되었어요.", icon=":material/flag:")
    else:
        st.toast("신고했어요. 확인 후 조치할게요.", icon=":material/flag:")
    st.rerun()


def render_report(comment: Comment) -> None:
    """남의 댓글 신고. 실수로 누르지 않게 한 번 더 확인한다. 이미 신고했으면 표시만 한다."""
    if comment["reported_by_me"]:
        st.caption(":material/flag: 신고함")
        return
    with st.popover("신고", icon=":material/flag:", type="tertiary"):
        st.caption(f"이 댓글을 신고할까요? 신고가 {REPORT_LIMIT}번 쌓이면 삭제돼요.")
        reported = st.button("신고하기", key=f"report_{comment['id']}", type="primary")
    if reported:
        report_comment(comment["id"])


def more_key(kind: str, target_id: int) -> str:
    return f"shown_{kind}_{target_id}"


def show_more(key: str, page: int) -> None:
    """보이는 개수를 한 페이지만큼 늘린다. 아직 한 번도 안 눌렀으면 첫 페이지에서 시작한다."""
    st.session_state[key] = st.session_state.get(key, page) + page


def visible_count(key: str, page: int, total: int) -> int:
    return min(st.session_state.get(key, page), total)


def render_more_button(key: str, page: int, total: int, label: str) -> None:
    """목록 아래의 '더보기' 버튼. 아직 안 보이는 항목이 남아 있을 때만 나온다."""
    hidden = total - visible_count(key, page, total)
    if hidden > 0:
        st.button(
            f"{label} {hidden}개 더보기",
            key=f"{key}_more",
            icon=":material/expand_more:",
            type="tertiary",
            on_click=show_more,
            args=(key, page),
        )


def render_comment(review_id: int, comment: Comment, is_reply: bool) -> None:
    """댓글 하나. 박스 없이 글만 두고, 버튼은 글자 폭만큼만 가로로 나열한다."""
    if comment["is_deleted"]:
        st.caption(comment["content"])
        return
    edited = " · 수정됨" if comment["updated_at"] else ""
    marker = ":material/subdirectory_arrow_right: " if is_reply else ""
    st.caption(
        f"{marker}**{escape_markdown(comment['author_name'])}** · "
        f"{format_datetime(comment['created_at'])}{edited}"
    )
    st.write(escape_markdown(comment["content"]))
    with st.container(horizontal=True, gap="small"):
        if not is_reply:
            render_reply_form(review_id, comment)
        if comment["is_mine"]:
            render_edit_form(comment)
            deleted = st.button(
                "삭제", key=f"del_{comment['id']}", icon=":material/delete:", type="tertiary"
            )
            if deleted and delete_comment(comment["id"]):
                st.rerun()
        elif auth.current_user() is not None:
            render_report(comment)


def render_thread(review_id: int, comment: Comment) -> None:
    """댓글 하나와 그 아래 답글들. 답글은 세로줄로 한 단계 들여써서 같은 댓글의 답글끼리 묶는다."""
    render_comment(review_id, comment, is_reply=False)
    replies = comment["replies"]
    if not replies:
        return
    with st.container(key=f"replies_{comment['id']}"):
        key = more_key("replies", comment["id"])
        for reply in replies[: visible_count(key, REPLIES_PAGE, len(replies))]:
            render_comment(review_id, reply, is_reply=True)
        render_more_button(key, REPLIES_PAGE, len(replies), "답글")


def render_new_comment_form(review_id: int) -> None:
    """리뷰에 다는 댓글. 폼을 목록 아래에 두면 마지막 댓글의 답글 폼처럼 보여서 팝오버로 뺐다."""
    with st.popover(
        "댓글 쓰기",
        icon=":material/edit_note:",
        type="tertiary",
        key=popover_key("new_comment_pop", review_id),
    ):
        if auth.current_user() is None:
            auth.login_notice("댓글은 로그인한 사람만 쓸 수 있어요.")
            return
        with st.form(f"new_comment_{review_id}", clear_on_submit=True):
            content = st.text_area(
                "이 리뷰에 댓글 쓰기", max_chars=COMMENT_MAX, key=f"nc_c_{review_id}"
            )
            submitted = st.form_submit_button("댓글 등록")
        if submitted:
            submit_comment(review_id, content, None)


def delete_review(review_id: int) -> None:
    if run_action("리뷰 삭제", lambda: get_api().delete_review(review_id)):
        st.session_state.pop(open_key(review_id), None)
        st.toast("리뷰를 삭제했어요.", icon=":material/delete:")
        close_popovers()
        st.rerun()


def update_review(review_id: int, content: str) -> bool:
    return run_action("리뷰 수정", lambda: get_api().update_review(review_id, content))


def render_review_edit(review: Review) -> None:
    """내가 쓴 리뷰에만 나오는 수정 버튼. 저장하면 감성분석을 다시 해서 점수도 바뀐다."""
    user = auth.current_user()
    if user is None or review["author_name"] != user["nickname"]:
        return
    with st.popover(
        "수정",
        icon=":material/edit:",
        type="tertiary",
        key=popover_key("review_edit_pop", review["id"]),
    ):
        key = f"review_edit_{review['id']}"
        with st.form(key):
            content = st.text_area(
                "리뷰 내용", value=review["content"], max_chars=REVIEW_MAX, key=f"{key}_c"
            )
            submitted = st.form_submit_button("저장")
        st.caption("저장하면 감성분석을 다시 해서 리뷰 온도에 반영돼요.")
    if submitted and content.strip() and update_review(review["id"], content.strip()):
        st.toast("리뷰를 수정했어요.", icon=":material/edit:")
        close_popovers()
        st.rerun()


def render_review_delete(review: Review) -> None:
    """내가 쓴 리뷰에만 나오는 삭제 버튼. 댓글도 함께 지워지므로 한 번 더 확인한다."""
    user = auth.current_user()
    if user is None or review["author_name"] != user["nickname"]:
        return
    with st.popover(
        "삭제",
        icon=":material/delete:",
        type="tertiary",
        key=popover_key("review_del_pop", review["id"]),
    ):
        st.caption("이 리뷰를 삭제할까요? 달린 댓글도 함께 삭제돼요.")
        confirmed = st.button("삭제하기", key=f"review_del_{review['id']}", type="primary")
    if confirmed:
        delete_review(review["id"])


def render_comments(review: Review) -> None:
    """리뷰 맨 아래 줄: [댓글 N개] [댓글 쓰기]. 댓글 N개를 누르면 목록이 펼쳐진다."""
    try:
        comments = get_api().list_comments(review["id"])
    except ApiError as exc:
        st.error(str(exc))
        return
    total = sum(1 + len(comment["replies"]) for comment in comments)
    is_open = st.session_state.get(open_key(review["id"]), False)
    with st.container(horizontal=True, gap="small"):
        st.button(
            f"댓글 {total}개",
            key=f"toggle_{review['id']}",
            icon=":material/expand_less:" if is_open else ":material/expand_more:",
            type="tertiary",
            on_click=toggle_comments,
            args=(review["id"],),
        )
        render_new_comment_form(review["id"])
        render_review_edit(review)
        render_review_delete(review)
    if is_open and comments:
        key = more_key("comments", review["id"])
        for comment in comments[: visible_count(key, COMMENTS_PAGE, len(comments))]:
            render_thread(review["id"], comment)
        render_more_button(key, COMMENTS_PAGE, len(comments), "댓글")


def render_review(review: Review) -> None:
    with st.container(border=True):
        sentiment = review["sentiment"]
        result = format_sentiment(sentiment["label"], sentiment["score"])
        if review["removed"]:
            st.caption(f"{review['author_name']} · {format_datetime(review['created_at'])}")
            st.markdown(f":gray[{REMOVED_NOTICE}]")
            render_review_delete(review)
            return
        st.caption(f"{review['author_name']} · {format_datetime(review['created_at'])} · {result}")
        st.write(escape_markdown(review["content"]))
        render_comments(review)


SORT_KEY = "review_sort"
RESET_FLAG = "review_list_reset"  # 리뷰를 쓴 뒤 다음 실행에서 최신순 첫 페이지로 돌린다


POSTER_WIDTH = 320
OVERVIEW_PREVIEW = 60  # 이보다 긴 줄거리만 3줄 잘라 보기 후보. 실제로 잘렸는지는 화면(JS)에서 판단


def toggle_overview(movie_id: int) -> None:
    key = f"overview_open_{movie_id}"
    st.session_state[key] = not st.session_state.get(key, False)


def render_overview(movie: Movie) -> None:
    """줄거리. 길면 세 줄까지만 보이고 끝이 …로 잘린다. 더보기로 펼치고 접기로 다시 줄인다."""
    overview = movie["overview"] or "줄거리 정보가 없어요."
    if len(overview) <= OVERVIEW_PREVIEW:
        st.write(overview)
        return
    expanded = st.session_state.get(f"overview_open_{movie['id']}", False)
    if expanded:
        st.write(overview)
    else:
        with st.container(key=f"overview_clamp_{movie['id']}"):
            st.write(overview)
    with st.container(key=f"overview_toggle_box_{movie['id']}"):  # CSS로 위쪽 여백을 줄인다
        st.button(
            "접기" if expanded else "더보기",
            key=f"overview_more_{movie['id']}",
            icon=":material/expand_less:" if expanded else ":material/expand_more:",
            type="tertiary",
            on_click=toggle_overview,
            args=(movie["id"],),
        )


def render_badges(movie: Movie) -> None:
    """장르·리뷰 온도·리뷰 수를 뱃지로 한 줄에 보여 준다."""
    temperature = format_temperature(movie["rating"])
    with st.container(horizontal=True, gap="small"):
        for genre in movie["genres"]:
            st.badge(genre, color="blue")
        if temperature is None:
            st.badge("리뷰 온도 -", icon=":material/thermostat:", color="gray")
        else:
            st.badge(f"리뷰 온도 {temperature}", icon=":material/thermostat:", color="orange")
        st.badge(f"리뷰 {movie['review_count']}개", icon=":material/chat:", color="green")


SIMILAR_COUNT = 6
SIMILAR_CARD_WIDTH = 140


def render_similar(movie_id: int) -> None:
    """예고편 아래 '비슷한 영화' 한 줄. 비슷한 영화가 없으면 줄 자체를 만들지 않는다."""
    similar = get_api().list_similar(movie_id, SIMILAR_COUNT)
    if not similar:
        return
    st.markdown("**비슷한 영화**")
    with st.container(key="row_similar", horizontal=True, wrap=False):
        for movie in similar:
            with st.container(
                border=True, key=f"card_similar_{movie['id']}", width=SIMILAR_CARD_WIDTH
            ):
                st.image(movie["poster_url"] or POSTER_PLACEHOLDER, width="stretch")
                st.markdown(f"**{escape_markdown(movie['title'])}**")
                st.button(
                    "보기",
                    key=f"similar_{movie['id']}",
                    on_click=open_detail,
                    args=(movie["id"],),
                    width="stretch",
                )


def delete_movie(movie_id: int) -> None:
    if run_action("영화 삭제", lambda: get_api().delete_movie(movie_id)):
        st.toast("영화를 삭제했어요.", icon=":material/delete:")
        close_detail()
        close_popovers()
        st.rerun()


def render_movie_delete(movie: Movie) -> None:
    """관리자에게만 보이는 영화 삭제 버튼. 리뷰와 댓글도 함께 지워지므로 한 번 더 확인한다."""
    if not auth.is_admin():
        return
    with st.popover(
        "영화 삭제",
        icon=":material/delete:",
        type="tertiary",
        key=popover_key("movie_del_pop", movie["id"]),
    ):
        st.caption("이 영화를 삭제할까요? 달린 리뷰와 댓글도 함께 삭제돼요.")
        confirmed = st.button("삭제하기", key=f"movie_del_{movie['id']}", type="primary")
    if confirmed:
        delete_movie(movie["id"])


def render_watchlist_button(movie: Movie) -> None:
    """로그인한 사용자에게만 보이는 담기·담기 취소 토글 버튼."""
    if auth.current_user() is None:
        return
    try:
        saved_ids = {item["id"] for item in get_api().list_watchlist()}
    except ApiError as exc:
        st.error(auth.error_text(exc))
        return
    saved = movie["id"] in saved_ids
    label = "담기 취소" if saved else "담기"
    icon = ":material/bookmark_remove:" if saved else ":material/bookmark_add:"
    if st.button(
        label,
        key=f"watchlist_toggle_{movie['id']}",
        icon=icon,
        type="secondary" if saved else "primary",
    ):
        action = "담기 취소" if saved else "담기"
        call = (
            (lambda: get_api().remove_watchlist(movie["id"]))
            if saved
            else (lambda: get_api().add_watchlist(movie["id"]))
        )
        if run_action(action, call):
            toast = "담기 목록에서 뺐어요." if saved else "내 영화에 담았어요."
            st.toast(toast, icon=icon)
            st.rerun()


def render_info(movie: Movie) -> None:
    """왼쪽: 포스터, 제목, 연도·감독, 뱃지, 줄거리. 오른쪽: 포스터와 같은 높이의 예고편."""
    poster_col, video_col = st.columns([2, 5], gap="large")
    with poster_col:
        st.image(movie["poster_url"] or POSTER_PLACEHOLDER, width=POSTER_WIDTH)
        st.subheader(escape_markdown(movie["title"]), anchor=False)
        st.caption(format_year(movie["release_date"]) + " · " + (movie["director"] or "감독 미상"))
        render_badges(movie)
        with st.container(horizontal=True, gap="small"):
            render_watchlist_button(movie)
            render_movie_delete(movie)
        st.markdown("**줄거리**")
        render_overview(movie)
    with video_col:
        trailer = get_api().get_trailer(movie["id"])
        if trailer:
            st.video(trailer, width="stretch")
        else:
            st.caption("등록된 예고편이 없어요.")
        render_similar(movie["id"])


def render_review_form(movie: Movie) -> None:
    """이 영화에 바로 리뷰를 쓴다(로그인 필요). 등록하면 감성분석이 실행되고 결과를 보여 준다."""
    user = auth.current_user()
    if user is None:
        auth.login_notice("리뷰는 로그인한 사람만 쓸 수 있어요.")
        return
    with st.form("detail_review_form", clear_on_submit=True):
        content = st.text_area(
            f"리뷰 내용 · 작성자 {user['nickname']}", max_chars=1000, key="dr_content"
        )
        _, button_col = st.columns([5, 1])  # 등록 버튼은 폼 오른쪽 끝에
        submitted = button_col.form_submit_button("리뷰 등록", type="primary", width="stretch")
    if not submitted:
        return
    if len(content.strip()) < reviews.MIN_CONTENT_LENGTH:
        st.error(f"리뷰는 {reviews.MIN_CONTENT_LENGTH}자 이상 써 주세요.")
        return
    try:
        get_api().create_review(movie["id"], content.strip())
    except ApiError as exc:
        st.error(auth.error_text(exc))
        return
    st.session_state[RESET_FLAG] = True
    st.rerun()


REVIEW_PAGE_SIZE = 5
REVIEW_SORTS = {"최신순": "latest", "댓글순": "comments"}
PAGER_WINDOW = 5  # 페이지 번호 버튼은 현재 페이지 주변 이만큼만 보여 준다


def page_key(movie_id: int) -> str:
    return f"review_page_{movie_id}"


def go_to_page(movie_id: int, page: int) -> None:
    st.session_state[page_key(movie_id)] = page


def reset_review_page(movie_id: int) -> None:
    st.session_state[page_key(movie_id)] = 1


def render_pager(movie_id: int, page: int, pages: int) -> None:
    """[<] 1 2 3 4 5 [>] 형태의 페이지 이동. 현재 페이지는 강조한다."""
    first = max(1, min(page - PAGER_WINDOW // 2, pages - PAGER_WINDOW + 1))
    numbers = range(first, min(pages, first + PAGER_WINDOW - 1) + 1)
    with st.container(horizontal=True, horizontal_alignment="center", gap="small"):
        st.button(
            "이전",
            key="rp_prev",
            icon=":material/chevron_left:",
            type="tertiary",
            disabled=page <= 1,
            on_click=go_to_page,
            args=(movie_id, page - 1),
        )
        for number in numbers:
            st.button(
                str(number),
                key=f"rp_{number}",
                type="primary" if number == page else "tertiary",
                on_click=go_to_page,
                args=(movie_id, number),
            )
        st.button(
            "다음",
            key="rp_next",
            icon=":material/chevron_right:",
            type="tertiary",
            disabled=page >= pages,
            on_click=go_to_page,
            args=(movie_id, page + 1),
        )


def render_reviews(movie_id: int) -> None:
    """리뷰 목록: 최신순·댓글순 정렬, 한 페이지 5개, 페이지 이동."""
    if st.session_state.pop(RESET_FLAG, False):  # 방금 리뷰를 썼다면 최신순 첫 페이지로
        st.session_state[SORT_KEY] = "최신순"
        reset_review_page(movie_id)
    sort_label = st.session_state.get(SORT_KEY, "최신순")
    page = st.session_state.get(page_key(movie_id), 1)
    try:
        reviews_on_page, total = get_api().list_reviews_page(
            movie_id, REVIEW_SORTS[sort_label], page, REVIEW_PAGE_SIZE
        )
        pages = max(1, -(-total // REVIEW_PAGE_SIZE))
        if page > pages:  # 마지막 페이지의 리뷰가 지워진 경우 등
            page = pages
            reset_review_page(movie_id)
            st.session_state[page_key(movie_id)] = page
            reviews_on_page, total = get_api().list_reviews_page(
                movie_id, REVIEW_SORTS[sort_label], page, REVIEW_PAGE_SIZE
            )
    except ApiError as exc:
        st.error(str(exc))
        return
    if total == 0:
        st.caption(":blue-background[아직 리뷰가 없어요. 첫 리뷰를 남겨 보세요.]")
        return
    title_col, sort_col = st.columns([1, 1], vertical_alignment="bottom")
    title_col.subheader(f"리뷰 {total}개", anchor=False)
    sort_col.radio(
        "정렬",
        list(REVIEW_SORTS),
        horizontal=True,
        key=SORT_KEY,
        label_visibility="collapsed",
        on_change=reset_review_page,
        args=(movie_id,),
    )
    for review in reviews_on_page:
        render_review(review)
    if pages > 1:
        render_pager(movie_id, page, pages)


def render(movie_id: int) -> None:
    st.html(DETAIL_CSS, unsafe_allow_javascript=True)
    if st.session_state.pop(SCROLL_TOP_FLAG, False):
        st.html(SCROLL_TOP_HTML, unsafe_allow_javascript=True)
    st.button(
        "영화 목록으로", on_click=close_detail, icon=":material/arrow_back:", key="detail_back"
    )
    try:
        movie = get_api().get_movie(movie_id)
    except ApiError as exc:
        st.error(str(exc))
        return
    render_info(movie)
    st.divider()
    render_reviews(movie_id)
    st.subheader("리뷰 쓰기", anchor=False)
    render_review_form(movie)
