# One image, three uses on Cloud Run (see deploy/deploy.sh):
#   web:     uvicorn app.main:app --host 0.0.0.0 --port 8080        (the default command)
#   worker:  uvicorn app.worker.http:app --host 0.0.0.0 --port 8080  (wakes on /tick)
#   migrate: python -m app.cli migrate                               (a job, run on each deploy)
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-inter fontconfig && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /srv/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev
COPY backend/ ./
COPY --from=web /web/dist /srv/web/dist
ENV PATH="/srv/backend/.venv/bin:$PATH" PYTHONPATH=/srv/backend
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
