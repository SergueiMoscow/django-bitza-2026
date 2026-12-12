FROM python:3.12
WORKDIR /app
ENV PYTHONPATH=/app
# UID/GID 1000 совпадают с sergey на хосте — файлы в bind-mount создаются от sergey.
RUN groupadd -g 1000 sergey && useradd -u 1000 -g 1000 -m sergey
# supercronic — планировщик для непривилегированных контейнеров (обычный cron требует root).
ADD https://github.com/aptible/supercronic/releases/download/v0.2.52/supercronic-linux-amd64 /tmp/supercronic
RUN echo "e618162b8c48b42027460defcfebf68349011c99c65e263a9965623a035be48f  /tmp/supercronic" | sha256sum -c - \
    && install -m 0755 /tmp/supercronic /usr/local/bin/supercronic \
    && rm /tmp/supercronic
COPY pyproject.toml poetry.lock /app/
COPY . /app
RUN pip install poetry && poetry config virtualenvs.create false && poetry install --no-root \
    && chown -R sergey:sergey /app
USER sergey
CMD ["/app/entrypoint.sh"]
