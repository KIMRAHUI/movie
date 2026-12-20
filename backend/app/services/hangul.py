"""한글 제목 검색: 글자 그대로 또는 초성(ㄱㅅㅊ)으로 찾는다."""

CHOSEONG = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
HANGUL_START = 0xAC00  # '가'
HANGUL_END = 0xD7A3  # '힣'
SYLLABLES_PER_INITIAL = 588  # 21개 중성 x 28개 종성


def initial_of(char: str) -> str:
    """한글 음절이면 첫 자음(초성)을, 아니면 소문자로 바꾼 글자를 돌려준다."""
    code = ord(char)
    if HANGUL_START <= code <= HANGUL_END:
        return CHOSEONG[(code - HANGUL_START) // SYLLABLES_PER_INITIAL]
    return char.lower()


def title_matches(query: str, title: str) -> bool:
    """검색어가 제목의 어느 부분과 맞으면 True. 공백과 대소문자는 무시한다.

    검색어 글자가 초성(ㄱ~ㅎ)이면 제목 글자의 초성과 비교하고, 아니면 글자 그대로 비교한다.
    그래서 "기생", "ㄱㅅㅊ", "ㄱ생충"이 모두 "기생충"에 맞는다.
    """
    wanted = "".join(query.split()).lower()
    text = "".join(title.split()).lower()
    if not wanted:
        return True
    for start in range(len(text) - len(wanted) + 1):
        window = text[start : start + len(wanted)]
        if all(
            want == char or (want in CHOSEONG and want == initial_of(char))
            for want, char in zip(wanted, window, strict=True)
        ):
            return True
    return False
