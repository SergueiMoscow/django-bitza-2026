from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from django.test import TestCase

from electricity.management.commands.sync_zigbee_readings import Command
from electricity.models import MeterReading
from rent.models import Room


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, sql, params=None):
        pass

    def fetchall(self):
        return self.rows


def ha_row(day: date, kwh: str):
    # Полдень МСК = 09:00 UTC того же дня.
    return (datetime(day.year, day.month, day.day, 9, 0, tzinfo=timezone.utc), Decimal(kwh))


class SyncZigbeeReadingsTest(TestCase):
    def setUp(self):
        self.room = Room.objects.create(shortname='108', name='108', type_watt_counter='A')
        self.today = date.today()
        self.command = Command()

    def test_daily_targets_cover_whole_period(self):
        start = self.today - timedelta(days=5)
        targets = self.command._build_target_dates(start, self.today)
        self.assertEqual(targets, [start + timedelta(days=i) for i in range(6)])

    def test_import_writes_one_reading_per_day(self):
        days = [self.today - timedelta(days=i) for i in (2, 1, 0)]
        cur = FakeCursor([ha_row(d, str(100 + i * 10)) for i, d in enumerate(days)])
        written, skipped = self.command._import_room(cur, self.room, '108', days, dry_run=False)
        self.assertEqual((written, skipped), (3, 0))
        readings = MeterReading.objects.filter(room=self.room).order_by('date')
        self.assertEqual([r.date for r in readings], days)
        self.assertEqual([r.kwt_count for r in readings], [Decimal('100'), Decimal('110'), Decimal('120')])
        self.assertTrue(all(r.user_id is None for r in readings))

    def test_gap_day_deduplicates_to_real_reading_date(self):
        days = [self.today - timedelta(days=i) for i in (2, 1, 0)]
        # Данные только за первый и последний день: средняя дата попадёт на ближайшую запись.
        cur = FakeCursor([ha_row(days[0], '100'), ha_row(days[2], '120')])
        written, skipped = self.command._import_room(cur, self.room, '108', days, dry_run=False)
        self.assertEqual((written, skipped), (2, 0))
        self.assertEqual(MeterReading.objects.filter(room=self.room).count(), 2)

    def test_no_data_near_target_is_skipped(self):
        day = self.today - timedelta(days=60)
        cur = FakeCursor([ha_row(day, '100')])
        written, skipped = self.command._import_room(cur, self.room, '108', [self.today], dry_run=False)
        self.assertEqual((written, skipped), (0, 1))
        self.assertEqual(MeterReading.objects.filter(room=self.room).count(), 0)

    def test_dry_run_writes_nothing(self):
        cur = FakeCursor([ha_row(self.today, '100')])
        written, skipped = self.command._import_room(cur, self.room, '108', [self.today], dry_run=True)
        self.assertEqual((written, skipped), (1, 0))
        self.assertEqual(MeterReading.objects.filter(room=self.room).count(), 0)

    def test_rerun_is_idempotent(self):
        cur = FakeCursor([ha_row(self.today, '100')])
        self.command._import_room(cur, self.room, '108', [self.today], dry_run=False)
        self.command._import_room(cur, self.room, '108', [self.today], dry_run=False)
        self.assertEqual(MeterReading.objects.filter(room=self.room).count(), 1)
