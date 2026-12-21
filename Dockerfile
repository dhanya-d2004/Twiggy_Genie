# Stage 1: Build React SPA with Node
FROM node:22-alpine AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm install
COPY frontend/ ./
RUN npm run build

# Stage 2: FastAPI + MCP + Genie Agent + Built Frontend
FROM python:3.12-slim
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend ./backend
COPY scripts ./scripts
COPY data ./data
COPY evals ./evals
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

EXPOSE 8000

# Idempotently seed database (safe on repeated restarts) and start uvicorn
CMD ["sh", "-c", "python scripts/seed.py && uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]

