FROM python:3.12
WORKDIR /app
ENV PYTHONPATH=/app
RUN apt-get update && apt-get install -y --no-install-recommends cron && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml poetry.lock /app/
COPY . /app
COPY cron.d/sync-zigbee /etc/cron.d/sync-zigbee
RUN chmod 0644 /etc/cron.d/sync-zigbee
RUN pip install poetry && poetry config virtualenvs.create false && poetry install --no-root
CMD ["/app/entrypoint.sh"]
