from datetime import date

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from rent.models import Room, Contract


class VacantRoomsTest(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user('u', password='p')
        self.client.force_authenticate(self.user)
        self.vacant = Room.objects.create(shortname='101', name='101', status='A')
        self.occupied = Room.objects.create(shortname='102', name='102', status='A')
        self.not_rented = Room.objects.create(shortname='103', name='103', status='B')
        self.former = Room.objects.create(shortname='104', name='104', status='A')
        Contract.objects.create(
            number='2026-01-01-102', room=self.occupied,
            date_begin=date(2026, 1, 1), pay_day=5, price=10000, status='A',
        )
        Contract.objects.create(
            number='2025-01-01-104', room=self.former,
            date_begin=date(2025, 1, 1), pay_day=5, price=10000, status='B',
        )

    def test_only_vacant_rentable_rooms(self):
        res = self.client.get('/api/rent/vacant-rooms/')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual([r['shortname'] for r in res.data], ['101', '104'])

    def test_room_freed_after_contract_closed(self):
        contract = Contract.objects.get(number='2026-01-01-102')
        contract.status = 'B'
        contract.save()
        res = self.client.get('/api/rent/vacant-rooms/')
        self.assertEqual([r['shortname'] for r in res.data], ['101', '102', '104'])
