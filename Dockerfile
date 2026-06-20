FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Resolve dependencies in their own layer so code edits don't bust the cache.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Bring in the application.
COPY . .

# Drop root privileges before running.
RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser

# Chainlit listens here. The host injects $PORT (8080 on App Platform);
# default to 8000 for a plain `docker run`.
EXPOSE 8000

CMD chainlit run web.py --host 0.0.0.0 --port ${PORT:-8000} --headless
