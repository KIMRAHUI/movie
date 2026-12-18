"""여러 화면이 함께 쓰는 CSS. 영화 카드(포스터 2:3, 제목 한 줄) 규칙."""

CARD_CSS = """
  /* 카드 높이를 맞춘다: 포스터는 2:3 고정, 제목은 한 줄, 넘치면 말줄임(…) */
  [class*="st-key-card_"] img {
    aspect-ratio: 2 / 3; object-fit: cover; width: 100%; border-radius: 6px;
  }
  /* 제목은 한 줄: 넘치면 말줄임(…). 버튼 글자는 건드리지 않도록 stMarkdown만 고른다 */
  [class*="st-key-card_"] [data-testid="stMarkdown"] p {
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin: 0;
  }
  [class*="st-key-card_"] button { justify-content: center; }
  [class*="st-key-card_"] button p { text-align: center; width: 100%; }
  [class*="st-key-card_"] [data-testid="stCaptionContainer"] {
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
"""
