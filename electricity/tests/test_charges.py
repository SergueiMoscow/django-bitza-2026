from datetime import date
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from electricity.models import MeterReading, ElectricityTariff, ElectricityFreeLimit
from rent.models import Room, Contract, Payment, ExpectedPayments


def previous_month() -> tuple[int, int]:
    d = date.today().replace(day=1) - relativedelta(months=1)
    return d.year, d.month


class ChargesTest(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user('u', password='p')
        self.client.force_authenticate(self.user)
        self.year, self.month = previous_month()
        self.month_start = date(self.year, self.month, 1)
        self.next_month_start = self.month_start + relativedelta(months=1)
        self.month_str = f'{self.year:04d}-{self.month:02d}'
        self.room = Room.objects.create(shortname='101', name='101', type_watt_counter='A')
        self.contract = Contract.objects.create(
            number=f'{self.month_start.isoformat()}-101',
            room=self.room, date_begin=self.month_start, pay_day=5, price=10000,
            status='A', free_kwt_limit=120,
        )
        # Полдень 1-го числа месяца и 1-го числа следующего: расход за месяц = 150 кВт·ч
        MeterReading.objects.create(room=self.room, date=self.month_start, kwt_count=1000, user=self.user)
        MeterReading.objects.create(room=self.room, date=self.next_month_start, kwt_count=1150, user=self.user)
        ElectricityTariff.objects.create(date_begin=self.month_start, price=Decimal('5.00'))

    def get_charges(self):
        res = self.client.get('/api/electricity/charges/', {'month': self.month_str})
        self.assertEqual(res.status_code, 200, res.data)
        return res.data['results']

    def test_over_limit_charges_full_consumption(self):
        results = self.get_charges()
        self.assertEqual(len(results), 1)
        row = results[0]
        self.assertEqual(row['room'], '101')
        self.assertEqual(row['consumption'], 150)
        self.assertEqual(row['limit'], 120)
        self.assertEqual(row['amount'], 750)
        self.assertFalse(row['paid'])

    def test_below_limit_zero(self):
        MeterReading.objects.filter(room=self.room, date=self.next_month_start).update(kwt_count=1100)
        row = self.get_charges()[0]
        self.assertEqual(row['consumption'], 100)
        self.assertEqual(row['amount'], 0)

    def test_limit_without_washing_machine(self):
        self.contract.free_kwt_limit = 100
        self.contract.save()
        MeterReading.objects.filter(room=self.room, date=self.next_month_start).update(kwt_count=1110)
        row = self.get_charges()[0]
        self.assertEqual(row['consumption'], 110)
        self.assertEqual(row['amount'], 550)

    def test_new_tariff_applies_to_whole_period(self):
        ElectricityTariff.objects.create(
            date_begin=self.month_start + relativedelta(days=15), price=Decimal('7.00'))
        row = self.get_charges()[0]
        self.assertEqual(row['tariff_price'], Decimal('7.00'))
        self.assertEqual(row['amount'], 1050)

    def test_no_tariff_amount_none(self):
        ElectricityTariff.objects.all().delete()
        row = self.get_charges()[0]
        self.assertIsNone(row['tariff_price'])
        self.assertIsNone(row['amount'])

    def test_partial_month_from_move_in_no_proration(self):
        move_in = self.month_start + relativedelta(days=10)
        self.contract.date_begin = move_in
        self.contract.save()
        MeterReading.objects.create(room=self.room, date=move_in, kwt_count=1000, user=self.user)
        MeterReading.objects.filter(room=self.room, date=self.month_start).update(kwt_count=900)
        row = self.get_charges()[0]
        self.assertEqual(row['date_begin'], move_in)
        self.assertEqual(row['consumption'], 150)
        self.assertEqual(row['limit'], 120)
        self.assertEqual(row['amount'], 750)

    def test_partial_month_until_move_out(self):
        move_out = self.month_start + relativedelta(days=15)
        self.contract.date_end = move_out
        self.contract.save()
        MeterReading.objects.create(room=self.room, date=move_out, kwt_count=1150, user=self.user)
        MeterReading.objects.filter(room=self.room, date=self.next_month_start).update(kwt_count=1200)
        row = self.get_charges()[0]
        self.assertEqual(row['date_end'], move_out)
        self.assertEqual(row['consumption'], 150)
        self.assertEqual(row['amount'], 750)

    def test_contract_without_limit_skipped(self):
        self.contract.free_kwt_limit = None
        self.contract.save()
        self.assertEqual(self.get_charges(), [])

    def test_pay_creates_electricity_payment(self):
        res = self.client.post('/api/electricity/charges/pay/', {
            'contract': self.contract.number, 'month': self.month_str, 'bank_account': 'Сбер',
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        payment = Payment.objects.get(type='Ele')
        self.assertEqual(payment.contract, self.contract)
        self.assertEqual(payment.room, self.room)
        self.assertEqual(payment.total, 750)
        self.assertEqual(payment.concept, f'Электричество за {self.month_str}')
        self.assertEqual(payment.bank_account, 'Сбер')
        row = self.get_charges()[0]
        self.assertTrue(row['paid'])
        self.assertEqual(row['paid_amount'], 750)

    def test_pay_twice_rejected(self):
        payload = {'contract': self.contract.number, 'month': self.month_str}
        self.assertEqual(self.client.post('/api/electricity/charges/pay/', payload, format='json').status_code, 201)
        res = self.client.post('/api/electricity/charges/pay/', payload, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(Payment.objects.filter(type='Ele').count(), 1)

    def test_pay_below_limit_rejected(self):
        MeterReading.objects.filter(room=self.room, date=self.next_month_start).update(kwt_count=1100)
        res = self.client.post('/api/electricity/charges/pay/', {
            'contract': self.contract.number, 'month': self.month_str,
        }, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertFalse(Payment.objects.filter(type='Ele').exists())

    def test_ele_payment_does_not_reduce_rent_debt(self):
        Payment.objects.create(
            type='Alq', contract=self.contract, room=self.room,
            date=self.month_start, amount=10000, discount=0, total=10000,
        )
        self.client.post('/api/electricity/charges/pay/', {
            'contract': self.contract.number, 'month': self.month_str,
        }, format='json')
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
