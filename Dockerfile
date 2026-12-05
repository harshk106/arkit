# Builds the dashboard frontend, then runs the FastAPI backend, which serves the built frontend
# as static files at "/" (see arkit/api/main.py) -- one service, one origin, no CORS wiring.

FROM node:20-slim AS frontend-build
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY arkit/ ./arkit/
RUN pip install --no-cache-dir -e .[ui]
COPY --from=frontend-build /app/frontend/dist ./frontend/dist

EXPOSE 8000
CMD ["sh", "-c", "uvicorn arkit.api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
