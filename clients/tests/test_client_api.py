from datetime import date

from django.contrib.auth.models import User
from django.test import override_settings
from rest_framework.test import APITestCase

from clients.services import LOGIN_ERRORS
from clients.tokens import ClientAccessToken
from electricity.models import MeterReading
from rent.models import Contact, Contract, Payment, normalize_phone, normalize_passport_password


class NormalizationTest(APITestCase):
    def test_phone_normalization(self):
        self.assertEqual(normalize_phone('+7 (999) 123-45-67'), '+79991234567')
        self.assertEqual(normalize_phone('8 999 123-45-67'), '+79991234567')
        self.assertEqual(normalize_phone('9991234567'), '+79991234567')
        self.assertEqual(normalize_phone(''), None)
        self.assertEqual(normalize_phone('abc'), None)

    def test_passport_password_normalization(self):
        self.assertEqual(normalize_passport_password('15 0', '590626'), '150590626')
        self.assertEqual(normalize_passport_password(None, 'AM3432820'), 'AM3432820')
        self.assertEqual(normalize_passport_password(None, None), None)


class ClientLoginTest(APITestCase):
    def setUp(self):
        self.contact = Contact.objects.create(
            surname='Иванов', name='Иван', phone='+79991234567',
            doc_series='1234', doc_number='567890',
        )
        self.login_url = '/api/clients/login/'

    def login(self, phone, password):
        return self.client.post(self.login_url, {'phone': phone, 'password': password}, format='json')

    def test_login_success(self):
        res = self.login('8 999 123-45-67', '1234567890')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertIn('access', res.data)
        self.assertEqual(res.data['contact']['id'], self.contact.id)

    def test_login_phone_not_found(self):
        res = self.login('80000000000', '1234567890')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data['detail'], LOGIN_ERRORS['phone_not_found'])

    def test_login_no_passport(self):
        Contact.objects.filter(pk=self.contact.pk).update(doc_series=None, doc_number=None)
        res = self.login('89991234567', 'anything')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data['detail'], LOGIN_ERRORS['no_passport'])

    def test_login_wrong_password(self):
        res = self.login('89991234567', '0000000000')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data['detail'], LOGIN_ERRORS['wrong_password'])

    def test_login_with_country_code_prefix(self):
        # Фронтенд шлёт "7"+локальные цифры; полный ввод с "+7" тоже должен проходить.
        res = self.login('79991234567', '1234567890')
        self.assertEqual(res.status_code, 200, res.data)
        res = self.login('+79991234567', '1234567890')
        self.assertEqual(res.status_code, 200, res.data)


class ClientLoginReportedCaseTest(APITestCase):
    """Точный кейс из бага: телефон +7 (999) 123-45-67, пароль = серия 1234 + номер 123456."""

    def setUp(self):
        self.contact = Contact.objects.create(
            surname='Тестовый', name='Клиент Системович', phone='+79991234567',
            doc_series='1234', doc_number='123456',
        )

    def test_login_reported_case(self):
        res = self.client.post('/api/clients/login/', {
            'phone': '79991234567', 'password': '1234123456',
        }, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertIn('access', res.data)
        self.assertEqual(res.data['contact']['id'], self.contact.id)

    def test_login_reported_case_full_phone(self):
        res = self.client.post('/api/clients/login/', {
            'phone': '+79991234567', 'password': '1234123456',
        }, format='json')
        self.assertEqual(res.status_code, 200, res.data)


class ClientHostHeaderTest(APITestCase):
    """Запрос на клиентский домен (bytza.ru/bytza.com) должен приниматься — в ALLOWED_HOSTS
    бэкенда обязаны быть эти домены (иначе Django отдаёт 400 DisallowedHost)."""

    def setUp(self):
        Contact.objects.create(
            surname='Тестовый', name='Клиент', phone='+79991234567',
            doc_series='1234', doc_number='123456',
        )

    @override_settings(ALLOWED_HOSTS=['testserver', 'bytza.ru', 'bytza.com'])
    def test_login_accepted_from_client_domain(self):
        res = self.client.post('/api/clients/login/', {
            'phone': '79991234567', 'password': '1234123456',
        }, format='json', HTTP_HOST='bytza.ru')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertIn('access', res.data)


class ClientAuthTest(APITestCase):
    def setUp(self):
        self.contact = Contact.objects.create(
            surname='Петров', name='Пётр', phone='+79990001122',
            doc_series='1111', doc_number='222222',
        )
        self.token = str(ClientAccessToken.for_client(self.contact))
        self.auth = f'Bearer {self.token}'

    def test_me_with_client_token(self):
        res = self.client.get('/api/clients/me/', HTTP_AUTHORIZATION=self.auth)
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['id'], self.contact.id)

    def test_me_without_token(self):
        res = self.client.get('/api/clients/me/')
        self.assertEqual(res.status_code, 401)

    def test_staff_token_rejected(self):
        from rest_framework_simplejwt.tokens import AccessToken
        user = User.objects.create_user('staff', password='p')
        staff = AccessToken.for_user(user)
        res = self.client.get('/api/clients/me/', HTTP_AUTHORIZATION=f'Bearer {str(staff)}')
        self.assertEqual(res.status_code, 401)


class ClientDataScopeTest(APITestCase):
    def setUp(self):
        self.contact = Contact.objects.create(
            surname='Сидоров', name='Сидор', phone='+79993334455',
            doc_series='2222', doc_number='333333',
        )
        self.other = Contact.objects.create(
            surname='Другой', name='Клиент', phone='+79996667788',
            doc_series='3333', doc_number='444444',
        )
        self.token = str(ClientAccessToken.for_client(self.contact))
        self.auth = f'Bearer {self.token}'
        self.room = None
        from rent.models import Room
        self.room = Room.objects.create(shortname='201', name='201', type_watt_counter='A')

    def make_contract(self, number, contact, status='A', date_begin=None, free_kwt_limit=120):
        return Contract.objects.create(
            number=number, room=self.room, date_begin=date_begin or date.today().replace(day=1),
            pay_day=5, price=10000, status=status, contact=contact, free_kwt_limit=free_kwt_limit,
        )

    def test_contracts_only_active_own(self):
        own_active = self.make_contract('C-1', self.contact, 'A')
        self.make_contract('C-2', self.contact, 'B')
        self.make_contract('C-3', self.other, 'A')
        res = self.client.get('/api/clients/contracts/', HTTP_AUTHORIZATION=self.auth)
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual([c['number'] for c in res.data], ['C-1'])

    def test_payments_only_alq_and_ele(self):
        contract = self.make_contract('C-4', self.contact)
        Payment.objects.create(type='Alq', contract=contract, room=self.room, date=date.today(), amount=1000, discount=0, total=1000)
        Payment.objects.create(type='Ele', contract=contract, room=self.room, date=date.today(), amount=500, discount=0, total=500)
        Payment.objects.create(type='Aju', contract=contract, room=self.room, date=date.today(), amount=100, discount=0, total=100)
        res = self.client.get('/api/clients/contracts/C-4/payments/', HTTP_AUTHORIZATION=self.auth)
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(set(p['type'] for p in res.data), {'Alq', 'Ele'})

    def test_cross_contract_payments_404(self):
        other_contract = self.make_contract('C-5', self.other)
        res = self.client.get('/api/clients/contracts/C-5/payments/', HTTP_AUTHORIZATION=self.auth)
        self.assertEqual(res.status_code, 404)

    def test_electricity_history_shape(self):
        contract = self.make_contract('C-6', self.contact, date_begin=date.today().replace(day=1))
        res = self.client.get('/api/clients/contracts/C-6/electricity/', HTTP_AUTHORIZATION=self.auth)
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['contract'], 'C-6')
        results = res.data['results']
        self.assertGreaterEqual(len(results), 1)
        row = results[0]
        for key in ('period_start', 'period_end', 'consumption', 'paid', 'amount'):
            self.assertIn(key, row)

    def test_electricity_history_includes_readings(self):
        month_start = date.today().replace(day=1)
        contract = self.make_contract('C-7', self.contact, date_begin=month_start)
        MeterReading.objects.create(room=self.room, date=month_start, kwt_count=1000, user=None)
        MeterReading.objects.create(room=self.room, date=date.today(), kwt_count=1150, user=None)
        res = self.client.get('/api/clients/contracts/C-7/electricity/', HTTP_AUTHORIZATION=self.auth)
        self.assertEqual(res.status_code, 200, res.data)
        self.assertIn('initial_reading', res.data)
        self.assertIn('current_reading', res.data)
        self.assertEqual(res.data['initial_reading']['kwt_count'], 1000.0)
        self.assertEqual(res.data['current_reading']['kwt_count'], 1150.0)
        row = res.data['results'][0]
        self.assertEqual(row['reading_start'], 1000.0)
        self.assertEqual(row['reading_end'], 1150.0)
        self.assertEqual(row['period_start'], month_start.isoformat())
        self.assertEqual(row['period_end'], date.today().isoformat())
        self.assertAlmostEqual(row['consumption'], 150.0)


class ClientChangePasswordTest(APITestCase):
    def setUp(self):
        self.contact = Contact.objects.create(
            surname='Кузнецов', name='Иван', phone='+79991112233',
            doc_series='4444', doc_number='555555',
        )
        self.token = str(ClientAccessToken.for_client(self.contact))
        self.auth = f'Bearer {self.token}'

    def test_change_password_and_invalidate_token(self):
        res = self.client.post('/api/clients/change-password/', {
            'old_password': '4444555555', 'new_password': 'secret123',
        }, format='json', HTTP_AUTHORIZATION=self.auth)
        self.assertEqual(res.status_code, 200, res.data)

        self.contact.refresh_from_db()
        self.assertEqual(self.contact.token_version, 1)

        # старый токен больше не действителен
        res = self.client.get('/api/clients/me/', HTTP_AUTHORIZATION=self.auth)
        self.assertEqual(res.status_code, 401)

        # старый пароль не работает, новый — работает
        res = self.client.post('/api/clients/login/', {'phone': '89991112233', 'password': '4444555555'}, format='json')
        self.assertEqual(res.status_code, 400)
        res = self.client.post('/api/clients/login/', {'phone': '89991112233', 'password': 'secret123'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)

    def test_change_password_wrong_old(self):
        res = self.client.post('/api/clients/change-password/', {
            'old_password': 'wrong', 'new_password': 'secret123',
        }, format='json', HTTP_AUTHORIZATION=self.auth)
        self.assertEqual(res.status_code, 400)
