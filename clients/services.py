from datetime import date

from django.contrib.auth.hashers import check_password, make_password
from django.utils import timezone

from electricity.services import (
    get_contract_charge_for_month,
    month_concept,
    calculate_readings_by_room_and_date,
)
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


def _reading_at(room_id: str, d: date) -> float | None:
    value = calculate_readings_by_room_and_date(room_id, d)
    if value is None:
        return None
    return round(float(value), 1)


def get_contract_electricity_history(contract) -> dict:
    """
    Помесячная история электричества по договору: показания счётчика (начальное на дату
    заезда, помесячные на конец периода, текущее) и начисления/потребление за каждый месяц.
    """
    today = timezone.localdate()
    room_id = contract.room.shortname
    has_counter = contract.room.type_watt_counter in ('M', 'A')

    initial_reading = current_reading = None
    if has_counter:
        initial = _reading_at(room_id, contract.date_begin)
        if initial is not None:
            initial_reading = {'date': contract.date_begin.isoformat(), 'kwt_count': initial}
        current = _reading_at(room_id, today)
        if current is not None:
            current_reading = {'date': today.isoformat(), 'kwt_count': current}

    result = []
    if not has_counter:
        return {'initial_reading': initial_reading, 'current_reading': current_reading, 'results': result}

    year, month = contract.date_begin.year, contract.date_begin.month
    while (year, month) <= (today.year, today.month):
        period = _month_period(contract, year, month, today)
        reading_start = reading_end = None
        reading_start_date = reading_end_date = None
        if period:
            reading_start = _reading_at(room_id, period[0])
            reading_end = _reading_at(room_id, period[1])
            reading_start_date = period[0].isoformat()
            reading_end_date = period[1].isoformat()
        charge = get_contract_charge_for_month(contract, year, month)
        if charge is not None:
            consumption = charge['consumption']
            limit = charge['limit']
            tariff_price = charge['tariff_price']
            amount = charge['amount']
        else:
            consumption = (
                round(reading_end - reading_start, 1)
                if (reading_start is not None and reading_end is not None)
                else None
            )
            limit = contract.free_kwt_limit
            tariff_price = None
            amount = None
        concept = month_concept(year, month)
        paid = Payment.objects.filter(contract=contract, type='Ele', concept=concept)
        result.append({
            'month': f'{year:04d}-{month:02d}',
            'reading_start': reading_start,
            'reading_start_date': reading_start_date,
            'reading_end': reading_end,
            'reading_end_date': reading_end_date,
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

    return {'initial_reading': initial_reading, 'current_reading': current_reading, 'results': result}
