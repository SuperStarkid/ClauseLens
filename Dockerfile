FROM node:24-bookworm-slim AS web
WORKDIR /web
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci --ignore-scripts
COPY apps/web/ ./
ENV NEXT_PUBLIC_CLAUSELENS_UPLOADS=1
RUN npm run build

FROM python:3.12-slim-bookworm
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.12.23 /uv /usr/local/bin/uv
COPY --from=web /usr/local/bin/node /usr/local/bin/node
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --group api --group llm --group documents
COPY packages packages
COPY services services
COPY --from=web /web/.next apps/web/.next
COPY --from=web /web/node_modules apps/web/node_modules
COPY --from=web /web/public apps/web/public
COPY apps/web/package.json apps/web/package.json
ENV NEXT_PUBLIC_CLAUSELENS_UPLOADS=1 API_BASE_URL=http://127.0.0.1:8000
CMD ["bash", "services/api/start-hosted.sh"]
