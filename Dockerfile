# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DJANGO_SETTINGS_MODULE=fuel_optimizer.settings

WORKDIR /app

RUN useradd --create-home --uid 1001 appuser

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=appuser:appuser . .

USER appuser

# Build-only secret. Runtime SECRET_KEY comes from Render and overrides nothing here
# because this value is not persisted as an image environment variable.
RUN SECRET_KEY=collectstatic-build-only \
    DEBUG=False \
    ALLOWED_HOSTS=localhost,127.0.0.1 \
    python manage.py collectstatic --noinput

EXPOSE 8000

# Render injects PORT (often 10000). Fall back to 8000 for local `docker run`.
# One worker matches the free instance's 512 MB memory budget.
CMD ["sh", "-c", "python manage.py migrate --noinput && exec gunicorn fuel_optimizer.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers ${WEB_CONCURRENCY:-1} --timeout 60 --access-logfile - --error-logfile -"]
