#!/bin/sh
# Зависимости устанавливаются на этапе сборки образа (poetry install в Dockerfile);
# на старте их не ставим — контейнер работает от непривилегированного пользователя.

echo "Applying database migrations"
poetry run python manage.py migrate --no-input

# Планировщик ежедневной синхронизации показаний (задачи в cron.d/sync-zigbee).
# Запускается здесь, чтобы унаследовать окружение контейнера (HA_DB_* и т.д.).
echo "Starting supercronic"
supercronic /app/cron.d/sync-zigbee &

# Start the main process
echo "Starting application"
poetry run gunicorn bitza.asgi:application -k uvicorn.workers.UvicornWorker -b :8087
