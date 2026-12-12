#!/bin/sh
# Apply database migrations
echo "Installing dependencies"
poetry install --no-root

echo "Applying database migrations"
poetry run python manage.py migrate --no-input

# Cron для ежедневной синхронизации показаний (задача в /etc/cron.d/sync-zigbee).
# Запускается здесь, чтобы унаследовать окружение контейнера (HA_DB_* и т.д.).
echo "Starting cron"
cron

# Start the main process
echo "Starting application"
poetry run gunicorn bitza.asgi:application -k uvicorn.workers.UvicornWorker -b :8087
