from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from dateutil.relativedelta import relativedelta
from django.contrib.auth.models import User
from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from electricity.models import MeterReading, ElectricityTariff, ElectricityFreeLimit
from electricity.services import get_contract_periods
from rent.models import Room, Contract, Payment, ExpectedPayments


TODAY = date(2026, 12, 20)


class PeriodsTest(SimpleTestCase):
    def make(self, date_begin, date_end=None):
        return SimpleNamespace(date_begin=date_begin, date_end=date_end)

    def test_periods_anchored_to_move_in(self):
        c = self.make(date(2026, 11, 20))
        periods = get_contract_periods(c, today=date(2027, 1, 15))
        self.assertEqual(periods, [
            (date(2026, 11, 20), date(2026, 12, 20)),
            (date(2026, 12, 20), date(2027, 1, 15)),
        ])

    def test_one_month_stay_gets_one_period(self):
        # Заезд 15.11, выезд 15.12 — ровно один период, а не два календарных.
        c = self.make(date(2026, 11, 15), date(2026, 12, 15))
        periods = get_contract_periods(c, today=date(2026, 12, 15))
        self.assertEqual(periods, [(date(2026, 11, 15), date(2026, 12, 15))])

    def test_move_out_truncates_last_period(self):
        c = self.make(date(2026, 11, 20), date(2026, 12, 5))
        periods = get_contract_periods(c, today=date(2027, 1, 15))
        self.assertEqual(periods, [(date(2026, 11, 20), date(2026, 12, 5))])

    def test_empty_when_move_in_in_future(self):
        c = self.make(date(2027, 1, 1))
        self.assertEqual(get_contract_periods(c, today=date(2026, 12, 20)), [])


class ChargesTest(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user('u', password='p')
        self.client.force_authenticate(self.user)
        self.today = TODAY
        self.date_begin = date(2026, 11, 20)
        self.period_end = date(2026, 12, 20)
        self.room = Room.objects.create(shortname='101', name='101', type_watt_counter='A')
        self.contract = Contract.objects.create(
            number='2026-11-20-101', room=self.room, date_begin=self.date_begin,
            pay_day=5, price=10000, status='A', free_kwt_limit=120,
        )
        MeterReading.objects.create(room=self.room, date=self.date_begin, kwt_count=1000, user=self.user)
        MeterReading.objects.create(room=self.room, date=self.period_end, kwt_count=1150, user=self.user)
        ElectricityTariff.objects.create(date_begin=self.date_begin, price=Decimal('5.00'))

    def get_charges(self):
        with patch('electricity.services.timezone.localdate', return_value=self.today):
            res = self.client.get('/api/electricity/charges/')
        self.assertEqual(res.status_code, 200, res.data)
        return res.data['results']

    def pay(self, **extra):
        payload = {'contract': self.contract.number, **extra}
        with patch('electricity.services.timezone.localdate', return_value=self.today):
            return self.client.post('/api/electricity/charges/pay/', payload, format='json')

    def test_over_limit_charges_full_consumption(self):
        results = self.get_charges()
        self.assertEqual(len(results), 1)
        row = results[0]
        self.assertEqual(row['room'], '101')
        self.assertEqual(row['date_begin'], self.date_begin)
        self.assertEqual(row['date_end'], self.period_end)
        self.assertEqual(row['consumption'], 150)
        self.assertEqual(row['limit'], 120)
        self.assertEqual(row['amount'], 750)
        self.assertFalse(row['paid'])

    def test_below_limit_zero(self):
        MeterReading.objects.filter(room=self.room, date=self.period_end).update(kwt_count=1100)
        row = self.get_charges()[0]
        self.assertEqual(row['consumption'], 100)
        self.assertEqual(row['amount'], 0)

    def test_new_tariff_applies_to_whole_period(self):
        ElectricityTariff.objects.create(
            date_begin=self.date_begin + relativedelta(days=15), price=Decimal('7.00'))
        row = self.get_charges()[0]
        self.assertEqual(row['tariff_price'], Decimal('7.00'))
        self.assertEqual(row['amount'], 1050)

    def test_no_tariff_amount_none(self):
        ElectricityTariff.objects.all().delete()
        row = self.get_charges()[0]
        self.assertIsNone(row['tariff_price'])
        self.assertIsNone(row['amount'])

    def test_contract_without_limit_skipped(self):
        self.contract.free_kwt_limit = None
        self.contract.save()
        self.assertEqual(self.get_charges(), [])

    def test_pay_creates_electricity_payment(self):
        res = self.pay(bank_account='Сбер')
        self.assertEqual(res.status_code, 201, res.data)
        payment = Payment.objects.get(type='Ele')
        self.assertEqual(payment.contract, self.contract)
        self.assertEqual(payment.total, 750)
        self.assertEqual(payment.concept, 'Электричество за 20.11.2026–20.12.2026')
        row = self.get_charges()[0]
        self.assertTrue(row['paid'])
        self.assertEqual(row['paid_amount'], 750)

    def test_pay_twice_rejected(self):
        self.assertEqual(self.pay().status_code, 201)
        res = self.pay()
        self.assertEqual(res.status_code, 400)
        self.assertEqual(Payment.objects.filter(type='Ele').count(), 1)

    def test_pay_below_limit_rejected(self):
        MeterReading.objects.filter(room=self.room, date=self.period_end).update(kwt_count=1100)
        res = self.pay()
        self.assertEqual(res.status_code, 400)
        self.assertFalse(Payment.objects.filter(type='Ele').exists())

    def test_ele_payment_does_not_reduce_rent_debt(self):
        Payment.objects.create(
            type='Alq', contract=self.contract, room=self.room,
            date=self.date_begin, amount=10000, discount=0, total=10000,
        )
        self.pay()
        expected = ExpectedPayments.objects.get(number=self.contract.number)
        self.assertEqual(expected.payed, Decimal('10000'))


class TariffLimitApiTest(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user('u', password='p')
        self.client.force_authenticate(self.user)

    def test_tariff_crud(self):
        res = self.client.post('/api/electricity/tariffs/', {'date_begin': '2027-01-01', 'price': '6.50'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        pk = res.data['id']
        res = self.client.get('/api/electricity/tariffs/')
        self.assertEqual(res.status_code, 200)
        self.assertIn('6.50', [t['price'] for t in res.data])
        res = self.client.delete(f'/api/electricity/tariffs/{pk}/')
        self.assertEqual(res.status_code, 204)
        self.assertFalse(ElectricityTariff.objects.filter(pk=pk).exists())

    def test_limit_crud_and_validation(self):
        res = self.client.post('/api/electricity/limits/', {
            'date_begin': '2027-01-01',
            'limit_with_washing_machine': 130,
            'limit_without_washing_machine': 110,
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        pk = res.data['id']
        res = self.client.post('/api/electricity/limits/', {
            'date_begin': '2027-02-01',
            'limit_with_washing_machine': 90,
            'limit_without_washing_machine': 110,
        }, format='json')
        self.assertEqual(res.status_code, 400)
        res = self.client.delete(f'/api/electricity/limits/{pk}/')
        self.assertEqual(res.status_code, 204)
        self.assertFalse(ElectricityFreeLimit.objects.filter(pk=pk).exists())

    def test_initial_limits_from_data_migration(self):
        limit = ElectricityFreeLimit.objects.get(date_begin=date(2026, 12, 1))
        self.assertEqual(limit.limit_with_washing_machine, 120)
        self.assertEqual(limit.limit_without_washing_machine, 100)


class ContractFormSelectionTest(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user('u', password='p')
        self.client.force_authenticate(self.user)
        self.room = Room.objects.create(shortname='101', name='101', type_watt_counter='A')

    def test_form_list_contains_2026(self):
        res = self.client.get('/api/rent/contract-forms/')
        self.assertEqual(res.status_code, 200)
        names = [f['name'] for f in res.data]
        self.assertIn('2026 Сушков', names)
        self.assertEqual(names[0], '2026 Сушков')

    def test_create_contract_with_form_and_limit(self):
        res = self.client.post('/api/rent/contracts/', {
            'date_begin': '2026-12-01', 'room': '101', 'pay_day': 5, 'price': 10000,
            'form': '2026 Сушков', 'free_kwt_limit': 120, 'kwt_price': '5.50',
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        contract = Contract.objects.get(pk=res.data['number'])
        self.assertEqual(contract.form_id, '2026 Сушков')
        self.assertEqual(contract.free_kwt_limit, 120)
        self.assertEqual(contract.kwt_price, Decimal('5.50'))

    def test_create_contract_without_form_uses_latest(self):
        res = self.client.post('/api/rent/contracts/', {
            'date_begin': '2026-12-01', 'room': '101', 'pay_day': 5, 'price': 10000,
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        contract = Contract.objects.get(pk=res.data['number'])
        self.assertEqual(contract.form_id, '2026 Сушков')
        self.assertIsNone(contract.free_kwt_limit)

    def test_room_washing_machine_field(self):
        res = self.client.patch('/api/rent/rooms/101/', {'has_washing_machine': True}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.room.refresh_from_db()
        self.assertTrue(self.room.has_washing_machine)

    def test_pdf_with_2026_form_contains_electricity_clause(self):
        from django.template.loader import render_to_string
        contract = Contract.objects.create(
            number='2026-12-01-101', room=self.room, date_begin=date(2026, 12, 1),
            pay_day=5, price=10000, status='A', form_id='2026 Сушков', free_kwt_limit=120,
            kwt_price=Decimal('5.50'),
        )
        html = render_to_string('contract_templates/Dogovor_Arendy_Bitza_2026.html', {
            'contract': contract, 'contact': contract.contact, 'room': contract.room,
            'date_begin': contract.date_begin, 'date_end': contract.date_begin + relativedelta(months=11),
        })
        self.assertIn('3.3.', html)
        self.assertIn('120 кВт·ч', html)
        self.assertIn('тариф составляет 5,50 руб.', html)
        res = self.client.post('/api/rent/generate-contract-pdf/', {'contract_id': contract.number}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['Content-Type'], 'application/pdf')
