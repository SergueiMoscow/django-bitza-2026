from datetime import date

from django.contrib.auth.hashers import check_password, make_password
from django.utils import timezone

from electricity.services import get_contract_charge_for_month, get_room_consumption, month_concept
from rent.models import Contact, Payment, normalize_phone, normalize_passport_password


LOGIN_ERRORS = {
    'phone_not_found': 'Телефон не найден. Обратитесь к администрации, чтобы внесли ваш телефон в базу.',
    'no_passport': 'Паспортные данные не указаны. Обратитесь к администрации.',
    'wrong_password': 'Неверный пароль (серия и номер паспорта).',
}


def _normalize_password_input(password) -> str:
    return (password or '').replace(' ', '').upper()


def verify_client_password(contact: Contact, password) -> bool:
    if contact.client_password_hash:
        return check_password(password, contact.client_password_hash)
    default = normalize_passport_password(contact.doc_series, contact.doc_number)
    if default is None:
        return False
    return _normalize_password_input(password) == default


def find_client_by_phone_and_password(phone, password):
    """Возвращает (contact, None) при успехе или (None, error_code)."""
    normalized_phone = normalize_phone(phone)
    if not normalized_phone:
        return None, 'phone_not_found'
    contacts = list(Contact.objects.filter(phone=normalized_phone))
    if not contacts:
        return None, 'phone_not_found'
    for contact in contacts:
        if verify_client_password(contact, password):
            return contact, None
    if any(normalize_passport_password(c.doc_series, c.doc_number) is None for c in contacts):
        return None, 'no_passport'
    return None, 'wrong_password'


def change_client_password(contact: Contact, new_password) -> None:
    contact.client_password_hash = make_password(new_password)
    contact.token_version += 1
    contact.save(update_fields=['client_password_hash', 'token_version'])


def _month_period(contract, year, month, today):
    """Границы расчётного периода месяца. Зеркалит логику electricity/services.py."""
    month_start = date(year, month, 1)
    next_month_start = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    period_begin = max(month_start, contract.date_begin)
    period_end = min(next_month_start, today)
    if contract.date_end:
        period_end = min(period_end, contract.date_end)
    if period_begin > period_end:
        return None
    return period_begin, period_end


def get_contract_electricity_history(contract) -> list[dict]:
    """Помесячная история потребления/начислений электричества по договору."""
    today = timezone.localdate()
    if contract.room.type_watt_counter not in ('M', 'A'):
        return []
    result = []
    year, month = contract.date_begin.year, contract.date_begin.month
    while (year, month) <= (today.year, today.month):
        charge = get_contract_charge_for_month(contract, year, month)
        if charge is not None:
            consumption = charge['consumption']
            limit = charge['limit']
            tariff_price = charge['tariff_price']
            amount = charge['amount']
        else:
            period = _month_period(contract, year, month, today)
            consumption = None
            if period:
                consumption = round(get_room_consumption(contract.room.shortname, period[0], period[1]), 1)
            limit = contract.free_kwt_limit
            tariff_price = None
            amount = None
        concept = month_concept(year, month)
        paid = Payment.objects.filter(contract=contract, type='Ele', concept=concept)
        result.append({
            'month': f'{year:04d}-{month:02d}',
            'consumption': consumption,
            'limit': limit,
            'tariff_price': float(tariff_price) if tariff_price is not None else None,
            'amount': amount,
            'paid': paid.exists(),
            'paid_amount': sum(p.total for p in paid),
        })
        month += 1
        if month == 13:
            month, year = 1, year + 1
    return result
