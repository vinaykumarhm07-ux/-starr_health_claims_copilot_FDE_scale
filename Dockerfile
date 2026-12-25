# Stage 1: Build React + Vite Officer Workbench SPA
FROM node:22-alpine AS ui-builder
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm install --silent
COPY frontend/ ./
RUN npm run build

# Stage 2: FastAPI + Tesseract (eng+hin) + OpenCV Runtime
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    STARR_DATA_DIR=/app/runtime_data \
    ENABLE_EVAL_HOOK=true \
    ENABLE_V2027_RULES=true \
    RULES_V2027_EFFECTIVE_DATE=2027-01-01 \
    OMP_THREAD_LIMIT=1 \
    DATA_RESIDENCY_REGION="ap-south-1 (India)"

RUN apt-get update -qq && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-eng \
    tesseract-ocr-hin \
    poppler-utils \
    libglib2.0-0 \
    libgl1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend/ ./backend/
COPY data/ ./data/
COPY evals/ ./evals/
COPY --from=ui-builder /ui/dist ./frontend/dist

RUN mkdir -p /app/runtime_data

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')" || exit 1

CMD ["sh", "-c", "uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
