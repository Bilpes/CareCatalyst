FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app

WORKDIR /app

# Dependencies first for layer caching.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Application source (repo root is the import root: apps/, services/, domain/, ...).
COPY . .

EXPOSE 8000

# Default: serve the API. The one-shot `migrator` service overrides this with
# `python -m apps.api.bootstrap --wait-sql --bootstrap --migrate --seed --init-qdrant`.
CMD ["uvicorn", "apps.api.main:create_app", "--factory", \
     "--host", "0.0.0.0", "--port", "8000"]
