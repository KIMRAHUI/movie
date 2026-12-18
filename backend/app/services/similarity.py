"""비슷한 영화 찾기: 장르 겹침 + 줄거리 글자 유사도 + 같은 감독.

무거운 모델(CLIP 등) 없이 DB 정보만으로 계산한다. 영화가 수백 편 수준이라 요청 때마다
전체를 훑어도 충분히 빠르다. 줄거리는 한국어 형태소 분석기 대신 글자 2개 묶음(bigram)의
TF-IDF 코사인 유사도로 비교한다.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass

GENRE_WEIGHT = 0.5
OVERVIEW_WEIGHT = 0.4
DIRECTOR_WEIGHT = 0.1
MIN_SCORE = 0.04  # 장르가 하나라도 겹치면 통과할 만큼 낮게 둔다 (같은 장르 영화를 추천하기 위해)
MIN_OVERVIEW_COSINE = (
    0.1  # 줄거리는 이 정도는 닮아야 점수에 넣는다 (흔한 글자 조합으로 생기는 잡음 제거)
)


@dataclass(frozen=True)
class MovieFeatures:
    id: int
    genres: frozenset[str]
    director: str | None
    overview: str | None


def bigrams(text: str | None) -> Counter[str]:
    """공백·기호를 뺀 글자 2개 묶음의 개수."""
    letters = re.sub(r"[\W_]+", "", text or "")
    return Counter(letters[i : i + 2] for i in range(len(letters) - 1))


def jaccard(left: frozenset[str], right: frozenset[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def tfidf(counts: Counter[str], idf: dict[str, float]) -> dict[str, float]:
    return {gram: count * idf.get(gram, 0.0) for gram, count in counts.items()}


def cosine(left: dict[str, float], right: dict[str, float]) -> float:
    dot = sum(weight * right.get(gram, 0.0) for gram, weight in left.items())
    norm = math.sqrt(sum(w * w for w in left.values())) * math.sqrt(
        sum(w * w for w in right.values())
    )
    return dot / norm if norm else 0.0


def rank_similar(
    target: MovieFeatures, others: list[MovieFeatures], limit: int = 6
) -> list[tuple[int, float]]:
    """target과 비슷한 영화 (id, 0~1 점수)를 점수 높은 순으로 최대 limit개 돌려준다."""
    candidates = [movie for movie in others if movie.id != target.id]
    grams = {movie.id: bigrams(movie.overview) for movie in [target, *candidates]}
    documents = len(grams)
    frequency: Counter[str] = Counter(gram for counts in grams.values() for gram in counts)
    idf = {gram: math.log((1 + documents) / (1 + count)) + 1 for gram, count in frequency.items()}
    target_vector = tfidf(grams[target.id], idf)

    scored: list[tuple[int, float]] = []
    for movie in candidates:
        score = GENRE_WEIGHT * jaccard(target.genres, movie.genres)
        overview_similarity = cosine(target_vector, tfidf(grams[movie.id], idf))
        if overview_similarity >= MIN_OVERVIEW_COSINE:
            score += OVERVIEW_WEIGHT * overview_similarity
        if target.director and target.director == movie.director:
            score += DIRECTOR_WEIGHT
        if score >= MIN_SCORE:
            scored.append((movie.id, round(score, 3)))
    scored.sort(key=lambda item: (-item[1], item[0]))
    return scored[:limit]
