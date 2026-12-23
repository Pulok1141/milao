# The web pages
FROM node:24-slim AS web
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts
COPY frontend/ ./
RUN npm run build

# The app, with the exact package versions from uv.lock
FROM python:3.13-slim AS app
RUN pip install --no-cache-dir uv
WORKDIR /src
COPY backend/ ./
COPY --from=web /app/backend/milao/static ./milao/static
ENV UV_PROJECT_ENVIRONMENT=/opt/milao UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
RUN uv sync --locked --no-dev --no-editable --extra cloud

# What runs: no build tools, no source folder, and not the root user
FROM python:3.13-slim
COPY --from=app /opt/milao /opt/milao
RUN useradd --uid 10001 --create-home milao && install --directory --owner milao /data
ENV PATH=/opt/milao/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATABASE_URL=sqlite:////data/milao.db
USER 10001
WORKDIR /data
VOLUME /data
EXPOSE 8000
HEALTHCHECK --start-period=90s --interval=30s --timeout=6s CMD ["milao", "health"]
CMD ["milao", "serve", "--host", "0.0.0.0"]
