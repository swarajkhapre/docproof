# syntax=docker/dockerfile:1

FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY web/ ./
RUN npm run build

FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv
COPY backend/requirements.txt .
RUN pip install -r requirements.txt \
 && useradd --system --uid 10001 --no-create-home docproof \
 && mkdir /data && chown docproof /data
COPY backend/app ./backend/app
COPY backend/data ./backend/data
COPY --from=web /web/dist ./web/dist
ENV DATA_DIR=/data
USER docproof
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=4s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"]
# One worker on purpose: the search index and the running eval live in this process.
CMD ["uvicorn", "--factory", "app.main:create_app", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "8000"]
