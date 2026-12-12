import os
from bisect import bisect_left
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import psycopg2
from django.core.management.base import BaseCommand
from django.utils import timezone

from electricity.models import MeterReading
from rent.models import Room

MOSCOW = ZoneInfo('Europe/Moscow')

# Комнаты, где название в bitza_ha отличается от нашего shortname.
# "Сруб" — один счётчик на всё здание "Рубленый дом", привязан к Д.00.
ROOM_NAME_OVERRIDES = {
    'Д.00': 'Сруб',
}

# Насколько далеко от целевой даты можно искать ближайшую реальную запись в bitza_ha.
SEARCH_WINDOW_DAYS = 10


class Command(BaseCommand):
    help = (
        'Импортирует показания автоматических (Zigbee) счётчиков из внешней БД bitza_ha '
        'в MeterReading — по одному показанию на день (ближайшее к полудню МСК). '
        'Дни оплаты по договорам входят как обычные дни. Идемпотентно, запускается ежедневно по крону.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run', action='store_true',
            help='Только показать, что будет сделано, без записи в БД.',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        ha_conn = psycopg2.connect(
            host=os.environ['HA_DB_HOST'],
            port=os.environ.get('HA_DB_PORT', '15432'),
            dbname=os.environ['HA_DB_NAME'],
            user=os.environ['HA_DB_USER'],
            password=os.environ['HA_DB_PASSWORD'],
        )
        try:
            with ha_conn.cursor() as cur:
                cur.execute('SELECT MIN(recorded_at) FROM meter_readings')
                row = cur.fetchone()
                if not row or row[0] is None:
                    self.stdout.write('В bitza_ha нет данных.')
                    return
                data_start = timezone.localtime(row[0], MOSCOW).date()
                today = timezone.localdate()
                targets = self._build_target_dates(data_start, today)

                total_written = 0
                total_skipped = 0
                for room in Room.objects.filter(type_watt_counter='A').order_by('shortname'):
                    ha_room_name = ROOM_NAME_OVERRIDES.get(room.shortname, room.shortname)
                    written, skipped = self._import_room(cur, room, ha_room_name, targets, dry_run)
                    total_written += written
                    total_skipped += skipped
                    self.stdout.write(
                        f'{room.shortname} (bitza_ha: "{ha_room_name}"): '
                        f'{len(targets)} целевых дат, записано {written}, пропущено (нет данных рядом) {skipped}'
                    )
        finally:
            ha_conn.close()

        suffix = ' (dry-run, ничего не записано)' if dry_run else ''
        self.stdout.write(self.style.SUCCESS(
            f'Готово{suffix}. Всего записано/обновлено: {total_written}, пропущено: {total_skipped}'
        ))

    def _build_target_dates(self, data_start: date, today: date) -> list[date]:
        # Каждый день периода: дневные точки дают точный расход за любое окно,
        # точки на pay_day и недельные точки для пустых комнат входят в них как обычные дни.
        return [data_start + timedelta(days=i) for i in range((today - data_start).days + 1)]

    def _import_room(self, cur, room: Room, ha_room_name: str, targets: list[date], dry_run: bool):
        # Все записи комнаты одним запросом; ближайшую к полудню ищем бинарным поиском,
        # чтобы не ходить в HA по запросу на каждую дату.
        cur.execute(
            'SELECT recorded_at, energy_kwh FROM meter_readings WHERE room = %s ORDER BY recorded_at',
            (ha_room_name,),
        )
        rows = cur.fetchall()
        timestamps = [row[0] for row in rows]

        # Несколько целевых дат могут попасть на одну реальную запись (пропуски в данных) —
        # пишем по дате РЕАЛЬНОГО снятия показания, дедуплицируя.
        by_date: dict[date, object] = {}
        skipped = 0
        for target_date in targets:
            target_ts = datetime(target_date.year, target_date.month, target_date.day, 12, 0, 0, tzinfo=MOSCOW)
            i = bisect_left(timestamps, target_ts)
            best = None
            best_diff = None
            for row in rows[max(0, i - 1):i + 1]:
                diff = abs(row[0] - target_ts)
                if diff <= timedelta(days=SEARCH_WINDOW_DAYS) and (best_diff is None or diff < best_diff):
                    best, best_diff = row, diff
            if best is None:
                skipped += 1
                continue
            recorded_at, energy_kwh = best
            actual_date = timezone.localtime(recorded_at, MOSCOW).date()
            by_date[actual_date] = energy_kwh

        written = 0
        for actual_date, energy_kwh in sorted(by_date.items()):
            if not dry_run:
                MeterReading.objects.update_or_create(
                    room=room,
                    date=actual_date,
                    # user default=0 на модели — реального пользователя с id=0 не существует,
                    # без явного None это упадёт на FK constraint.
                    defaults={'kwt_count': energy_kwh, 'user': None},
                )
            written += 1
        return written, skipped
