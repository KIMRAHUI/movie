"""글자를 칠 때마다 검색어를 반영하는 입력창 (streamlit-keyup 래퍼).

AppTest는 커스텀 컴포넌트(st_keyup) 입력을 직접 다루지 못하므로,
테스트에서는 이 모듈의 `st_keyup`을 `st.text_input`으로 바꿔 끼워 검증한다.
"""

from collections.abc import Callable
from typing import Literal

from st_keyup import st_keyup  # type: ignore[import-untyped]

DEFAULT_DEBOUNCE_MS = 300


def search_input(
    label: str,
    *,
    key: str,
    placeholder: str = "",
    max_chars: int | None = None,
    label_visibility: Literal["visible", "hidden", "collapsed"] = "visible",
    on_change: Callable[[], None] | None = None,
    debounce: int = DEFAULT_DEBOUNCE_MS,
) -> str:
    """디바운스(기본 300ms)를 적용한 실시간 검색 입력창."""
    value = st_keyup(
        label,
        key=key,
        placeholder=placeholder,
        max_chars=max_chars,
        label_visibility=label_visibility,
        on_change=on_change,
        debounce=debounce,
    )
    return str(value) if value else ""
