# CineMood

영화 정보를 등록하고 리뷰를 남기면, 한국어 감성분석 모델이 리뷰를 자동으로 분석해 **영화별 평점(리뷰 온도)** 으로 보여 주는 웹 서비스입니다.
코드잇 AI 엔지니어링 과정 미션 18 (개인 프로젝트)

| 구분 | 주소 |
| --- | --- |
| 서비스 (Streamlit) | https://mooviemoovie.streamlit.app |
| API 문서 (FastAPI `/docs`) | https://cinemood-api-919843859702.asia-northeast3.run.app/docs |
| 소스 코드 | https://github.com/KIMRAHUI/movie |

> 백엔드는 SQLite를 쓰기 때문에 Cloud Run이 새로 배포되면 DB가 초기 데이터(영화 3편, 영화마다 리뷰 12개)로 돌아갑니다.

## 구조

```
사용자 ─ Streamlit(frontend/) ─ REST ─ FastAPI(backend/) ─ SQLite
                                         ├─ 감성분석: ONNX int8 (프로세스 내부)
                                         └─ TMDB API (영화 검색·포스터)
```

```
frontend/   Streamlit 앱 (app.py, views/, api.py, tests/)
backend/    FastAPI 앱 (app/, scripts/, models/, tests/, Dockerfile)
cloudbuild.yaml   백엔드 자동 배포 (Cloud Build → Cloud Run)
```

## 기능

**기본**
- 영화 목록(제목, 포스터, 평균 평점), 영화 추가(제목, 개봉일, 감독, 장르, 포스터 URL)
- 백엔드: 영화 등록·목록·단건 조회·삭제

**심화**
- 리뷰 등록 시 감성분석 자동 실행, 결과(긍정/중립/부정, 0~10점) 표시
- 최근 리뷰 10개(영화 ID, 작성일, 내용, 감성)
- 평점 = 해당 영화 리뷰 감성 점수의 평균 (화면에는 ×10 한 "리뷰 온도")
- 경량·양자화 감성 모델, Streamlit Cloud 배포

**추가**
- 회원가입·로그인(JWT), 내 리뷰 수정(감성분석 재실행)·삭제
- 댓글·대댓글, 신고(서로 다른 3명이 신고하면 삭제 처리)
- TMDB에서 영화 검색·가져오기, 예고편, 비슷한 영화 추천
- 요청 속도 제한, 중복 리뷰 차단, 동시 추론 제한

## 감성분석 모델

- 기반: `daekeun-ml/koelectra-small-v3-nsmc`
- PyTorch 모델을 ONNX로 변환하고 onnxruntime 동적 양자화(int8)로 줄였습니다 (`backend/scripts/export_onnx.py`).
- NSMC 테스트 정확도 89.3%, 요청 1건 약 3.7 ms (배치 1, 스레드 1, 토크나이징 포함, 캐시 없음) (`backend/scripts/benchmark_onnx.py`).
- 긍정 확률 p ≥ 0.6 긍정, p ≤ 0.4 부정, 그 사이 중립. 점수 = p × 10.

## 실행 방법

[uv](https://docs.astral.sh/uv/)가 필요합니다. 저장소 루트에서 실행합니다.

```bash
cp .env.example .env        # TMDB_API_KEY 입력 (SECRET_KEY도 직접 정해 넣기)
uv sync

# 백엔드 → http://localhost:8000/docs
uv run uvicorn backend.app.main:app --reload

# 프론트엔드 (다른 터미널) → http://localhost:8501
uv run streamlit run frontend/app.py
```

프론트엔드가 바라보는 백엔드 주소는 환경변수 `API_BASE_URL`로 바꿉니다(기본값 `http://127.0.0.1:8000`).

Docker로 백엔드만 실행하려면:

```bash
docker build -t cinemood-api backend
docker run -p 8000:8000 -e SECRET_KEY=change-me cinemood-api
```

## 테스트·점검

```bash
uv run pytest
uv run ruff check .
uv run mypy .
```

## 배포

- **백엔드**: Docker 이미지를 Artifact Registry에 올리고 Cloud Run(서울 리전)에서 실행합니다. `SECRET_KEY`, `TMDB_API_KEY`는 서비스 환경변수로만 주입하고 저장소에는 넣지 않습니다.
- **자동 배포**: `main` 브랜치에서 `backend/**` 또는 `cloudbuild.yaml`이 바뀌면 Cloud Build 트리거(`deploy-backend`)가 build → push → deploy를 실행합니다.
- **프론트엔드**: Streamlit Community Cloud가 `main` 브랜치를 보고 자동으로 다시 배포합니다.

## 출처

영화 정보와 포스터는 TMDB API를 사용했습니다. This product uses the TMDB API but is not endorsed or certified by TMDB.
