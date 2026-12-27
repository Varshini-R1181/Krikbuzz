# Stage 1: build the React + Vite frontend
FROM node:22-slim AS frontend-builder
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts
COPY frontend/ ./
RUN npm run build

# Stage 2: run FastAPI (single worker) serving API + built frontend as non-root
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    FRONTEND_DIST_DIR=/app/frontend/dist

RUN useradd --create-home --shell /bin/sh appuser
WORKDIR /app
RUN chown appuser:appuser /app

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --only-binary :all: -r requirements.txt

COPY --chown=appuser:appuser backend/app ./app
COPY --chown=appuser:appuser --from=frontend-builder /frontend/dist ./frontend/dist

USER appuser
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
