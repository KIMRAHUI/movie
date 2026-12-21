"""Streamlit 진입점. 실행: uv run streamlit run frontend/app.py"""

import sys
from pathlib import Path

# streamlit run은 이 파일이 있는 폴더만 import 경로에 넣는다. 저장소 루트를 추가해야
# `frontend.*`(그리고 배포 때 함께 띄울 `backend.*`)를 불러올 수 있다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st  # noqa: E402

from frontend import auth  # noqa: E402
from frontend.session import keep_client_id, show_backend_status  # noqa: E402
from frontend.views import movie_add, movie_list, my_page, reviews  # noqa: E402

st.set_page_config(page_title="CineMood", page_icon=":material/movie:", layout="wide")

with st.sidebar:
    st.header("CineMood")
show_backend_status()
keep_client_id()
auth.restore_login()
auth.render_sidebar()
auth.apply_cookie_op()

pages = [
    st.Page(
        movie_list.render,
        title="영화 목록",
        icon=":material/movie:",
        url_path="movies",
        default=True,
    ),
]
if auth.is_admin():
    pages.append(
        st.Page(movie_add.render, title="영화 추가", icon=":material/add_circle:", url_path="add")
    )
pages.append(
    st.Page(reviews.render, title="리뷰", icon=":material/rate_review:", url_path="reviews")
)
pages.append(st.Page(my_page.render, title="내 영화", icon=":material/bookmark:", url_path="my"))
navigation = st.navigation(pages)
if auth.take_logout_redirect():
    # 로그아웃하면 보던 페이지(상세 화면 포함)를 떠나 영화 목록 첫 화면으로 간다
    st.query_params.clear()
    st.switch_page(pages[0])
navigation.run()
