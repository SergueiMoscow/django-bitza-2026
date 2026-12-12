from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase

from electricity.models import MeterReading
from electricity.repository import get_next_readings_by_room_and_date
from electricity.services import calculate_readings_by_room_and_date, get_room_consumption
from rent.models import Room


class ConsumptionWindowTest(TestCase):
    def setUp(self):
        self.room = Room.objects.create(shortname='108', name='108', type_watt_counter='A')
        self.today = date.today()
        # Интервал 20 дней, расход 200 кВт -> 10 кВт/день.
        MeterReading.objects.create(room=self.room, date=self.today - timedelta(days=30), kwt_count=100, user=None)
        self.last = MeterReading.objects.create(room=self.room, date=self.today - timedelta(days=10), kwt_count=300, user=None)

    def test_interpolation_between_readings(self):
        self.assertEqual(calculate_readings_by_room_and_date('108', self.today - timedelta(days=20)), Decimal('200'))

    def test_exact_date_returns_reading(self):
        self.assertEqual(calculate_readings_by_room_and_date('108', self.today - timedelta(days=10)), Decimal('300'))

    def test_extrapolation_after_last_reading(self):
        self.assertEqual(calculate_readings_by_room_and_date('108', self.today), Decimal('400'))

    def test_rolling_window_includes_days_after_last_reading(self):
        self.assertEqual(get_room_consumption('108', self.today - timedelta(days=30), self.today), Decimal('300'))

    def test_next_reading_fallback_returns_last(self):
        self.assertEqual(get_next_readings_by_room_and_date('108', self.today), self.last)

    def test_single_reading_not_extrapolated(self):
        Room.objects.create(shortname='109', name='109', type_watt_counter='A')
        MeterReading.objects.create(room_id='109', date=self.today - timedelta(days=5), kwt_count=50, user=None)
        self.assertEqual(calculate_readings_by_room_and_date('109', self.today), Decimal('50'))
        self.assertEqual(get_room_consumption('109', self.today - timedelta(days=30), self.today), Decimal('0'))
