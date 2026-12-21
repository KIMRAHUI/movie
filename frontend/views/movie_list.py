"""영화 목록 페이지.

기본은 넷플릭스처럼 줄(최근 등록, 인기, 장르별)로 보여 주고,
'전체 보기'나 검색을 하면 격자로 보여 준다.
"""

import streamlit as st

from frontend.api import ApiError, Movie
from frontend.format import escape_markdown, format_rating, format_year
from frontend.placeholder import POSTER_PLACEHOLDER
from frontend.session import get_api
from frontend.styles import CARD_CSS
from frontend.views import movie_detail
from frontend.views.search_input import search_input

GRID_COLUMNS = 4
ROW_SIZE = 20  # 한 줄에 담을 영화 수. 화면보다 많으면 옆으로 스크롤한다
CARD_WIDTH = 220  # 줄 안 카드의 너비(px)
GENRE_ROWS = 5  # 장르 줄은 영화가 많은 장르부터 이만큼만
MODE_HOME = "홈"
MODE_ALL = "전체 보기"
SORT_OPTIONS = {"최신 등록순": "latest", "인기순": "popular"}


def render_card(movie: Movie, compact: bool = False, key_prefix: str = "card") -> None:
    """compact는 한 줄에 여러 편을 늘어놓는 홈 화면용: 포스터, 제목, 리뷰 온도만 보여 준다."""
    with st.container(
        border=True,
        key=f"card_{key_prefix}_{movie['id']}",
        width=CARD_WIDTH if compact else "stretch",
    ):
        st.image(movie["poster_url"] or POSTER_PLACEHOLDER, width="stretch")
        st.markdown(f"**{escape_markdown(movie['title'])}**")
        if compact:
            st.caption(format_rating(movie["rating"], movie["review_count"]))
            render_detail_button(movie, key_prefix)
            return
        st.caption(format_year(movie["release_date"]) + " · " + (movie["director"] or "감독 미상"))
        st.write(format_rating(movie["rating"], movie["review_count"]))
        st.caption(" · ".join(movie["genres"]) or "장르 미상")
        render_detail_button(movie, key_prefix)


def render_detail_button(movie: Movie, key_prefix: str) -> None:
    """같은 영화가 여러 줄에 나올 수 있으니 줄마다 다른 key를 쓴다."""
    st.button(
        "상세 보기",
        key=f"{key_prefix}_{movie['id']}",
        on_click=movie_detail.open_detail,
        args=(movie["id"],),
        width="stretch",
    )


def render_grid(movies: list[Movie]) -> None:
    st.caption(f"총 {len(movies)}편")
    for start in range(0, len(movies), GRID_COLUMNS):
        columns = st.columns(GRID_COLUMNS)
        for column, movie in zip(columns, movies[start : start + GRID_COLUMNS], strict=False):
            with column:
                render_card(movie, key_prefix="grid")


ROW_SCROLL_TEMPLATE = """
<style>
  /*CARD_CSS*/
  [class*="st-key-row_"] { scrollbar-width: none; }
  [class*="st-key-row_"]::-webkit-scrollbar { display: none; }
</style>
<script>
  // 포스터 줄 위에서 휠을 굴리면 페이지가 아니라 줄이 좌우로 움직이게 한다.
  // 줄의 끝에 닿았거나 넘치지 않는 줄이면 원래대로 페이지가 스크롤된다.
  if (!window.__rowWheelInstalled) {
    window.__rowWheelInstalled = true;
    document.addEventListener("wheel", (event) => {
      const row = event.target.closest && event.target.closest('[class*="st-key-row_"]');
      if (!row || Math.abs(event.deltaY) < Math.abs(event.deltaX)) return;
      const max = row.scrollWidth - row.clientWidth;
      const goingRight = event.deltaY > 0;
      const atEnd = goingRight ? row.scrollLeft >= max - 1 : row.scrollLeft <= 0;
      if (max <= 0 || atEnd) return;
      row.scrollLeft += event.deltaY;
      event.preventDefault();
    }, { passive: false });
  }
</script>
"""

ROW_SCROLL_HTML = ROW_SCROLL_TEMPLATE.replace("/*CARD_CSS*/", CARD_CSS)


def render_row(title: str, movies: list[Movie], key_prefix: str) -> None:
    """영화 한 줄. 보여 줄 영화가 없으면 줄 자체를 만들지 않는다."""
    if not movies:
        return
    st.subheader(title)
    # key를 주면 st-key-row_... 클래스가 붙어서 아래 CSS·스크립트가 이 줄만 골라 쓴다
    with st.container(key=f"row_{key_prefix}", horizontal=True, wrap=False):
        for movie in movies:
            render_card(movie, compact=True, key_prefix=key_prefix)


def render_home() -> None:
    api = get_api()
    render_row("최근 등록", api.list_movies(sort="latest", limit=ROW_SIZE), "recent")
    popular = api.list_movies(sort="popular", limit=ROW_SIZE)
    render_row("인기", [m for m in popular if m["review_count"] > 0], "popular")
    for genre in api.list_genres()[:GENRE_ROWS]:
        render_row(
            genre["name"],
            api.list_movies(genre=genre["name"], sort="popular", limit=ROW_SIZE),
            f"genre_{genre['name']}",
        )


def render_all(query: str) -> None:
    sort_label = st.selectbox("정렬", list(SORT_OPTIONS), key="list_sort")
    movies = get_api().list_movies(query or None, sort=SORT_OPTIONS[sort_label], limit=100)
    if not movies:
        st.info("조건에 맞는 영화가 없습니다. '영화 추가'에서 등록해 보세요.")
        return
    render_grid(movies)


def render() -> None:
    detail_id = movie_detail.current_movie_id()
    if detail_id is not None:
        movie_detail.render(detail_id)
        return
    st.title("영화 목록")
    st.html(ROW_SCROLL_HTML, unsafe_allow_javascript=True)
    mode_col, search_col = st.columns([1, 3])
    mode = mode_col.radio(
        "보기",
        [MODE_HOME, MODE_ALL],
        horizontal=True,
        key="list_mode",
        label_visibility="collapsed",
    )
    with search_col:
        query = search_input(
            "제목 검색",
            key="list_query",
            placeholder="제목 또는 초성 (예: ㅋㅌ)",
            label_visibility="collapsed",
        ).strip()

    try:
        if query or mode == MODE_ALL:
            render_all(query)
        else:
            render_home()
    except ApiError as exc:
        st.error(str(exc))
