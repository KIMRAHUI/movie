FROM python:3.12-slim

# 코드가 backend.app... 형태로 import하므로 /app/backend 아래에 둔다
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . /app/backend

# Cloud Run은 PORT 환경변수로 포트를 알려 준다. 없으면 8000
ENV PORT=8000
EXPOSE 8000

CMD ["sh", "-c", "uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT}"]
