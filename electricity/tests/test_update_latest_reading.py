from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from electricity.models import MeterReading
from rent.models import Room


class UpdateLatestReadingTest(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user('u', password='p')
        self.client.force_authenticate(self.user)
        self.room = Room.objects.create(shortname='101', name='101', type_watt_counter='M')
        self.today = date.today()
        self.prev = MeterReading.objects.create(room=self.room, date=self.today - timedelta(days=30), kwt_count=100, user=self.user)
        self.last = MeterReading.objects.create(room=self.room, date=self.today - timedelta(days=1), kwt_count=1500, user=self.user)
        self.url = f'/api/electricity/latest/{self.room.pk}/'

    def test_fix_value_of_latest_reading(self):
        res = self.client.patch(self.url, {'kwt_count': '150.5'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.last.refresh_from_db()
        self.prev.refresh_from_db()
        self.assertEqual(self.last.kwt_count, Decimal('150.5'))
        self.assertEqual(self.last.user, self.user)
        self.assertEqual(self.prev.kwt_count, Decimal('100'))

    def test_fix_date(self):
        res = self.client.patch(self.url, {'kwt_count': '150', 'date': self.today.isoformat()}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.last.refresh_from_db()
        self.assertEqual(self.last.date, self.today)

    def test_value_below_previous_rejected(self):
        res = self.client.patch(self.url, {'kwt_count': '99'}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('kwt_count', res.data)

    def test_date_not_after_previous_rejected(self):
        res = self.client.patch(self.url, {'kwt_count': '150', 'date': self.prev.date.isoformat()}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('date', res.data)

    def test_future_date_rejected(self):
        res = self.client.patch(
            self.url, {'kwt_count': '150', 'date': (self.today + timedelta(days=1)).isoformat()}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_room_without_readings_404(self):
        Room.objects.create(shortname='102', name='102', type_watt_counter='M')
        res = self.client.patch('/api/electricity/latest/102/', {'kwt_count': '1'}, format='json')
        self.assertEqual(res.status_code, 404)
