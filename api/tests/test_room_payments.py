from datetime import date, timedelta

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from rent.models import Room, Contract, Payment


class RoomPaymentsScopeTest(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user('u', password='p')
        self.client.force_authenticate(self.user)
        self.room = Room.objects.create(shortname='101', name='101')
        today = date.today()
        self.old_contract = Contract.objects.create(
            room=self.room, number='OLD', date_begin=today - timedelta(days=800),
            pay_day=1, price=1000, status='C',
        )
        self.contract = Contract.objects.create(
            room=self.room, number='NEW', date_begin=today - timedelta(days=200),
            pay_day=1, price=1000, status='A',
        )
        self.recent = self._pay(self.contract, today - timedelta(days=10))
        self._pay(self.contract, today - timedelta(days=150))  # текущий договор, но старше 3 мес.
        self._pay(self.old_contract, today - timedelta(days=20))  # свежая, но по прошлому договору

    def _pay(self, contract, d):
        return Payment.objects.create(type='Alq', room=self.room, contract=contract, date=d, amount=1000, discount=0, total=1000)

    def url(self, **params):
        q = '&'.join(f'{k}={v}' for k, v in params.items())
        return f'/api/rent/rooms/{self.room.pk}/payments/' + (f'?{q}' if q else '')

    def test_default_is_current_contract_last_3_months(self):
        res = self.client.get(self.url())
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['scope'], 'current')
        self.assertEqual(res.data['payments']['count'], 1)
        self.assertEqual(res.data['payments']['results'][0]['date'], self.recent.date.isoformat())

    def test_scope_all_returns_every_payment_of_room(self):
        res = self.client.get(self.url(scope='all'))
        self.assertEqual(res.data['scope'], 'all')
        self.assertEqual(res.data['payments']['count'], 3)

    def test_no_active_contract_current_is_empty(self):
        self.contract.status = 'C'
        self.contract.save()
        res = self.client.get(self.url())
        self.assertIsNone(res.data['contract'])
        self.assertEqual(res.data['payments']['count'], 0)
        self.assertEqual(self.client.get(self.url(scope='all')).data['payments']['count'], 3)
