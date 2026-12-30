from datetime import date

from django.contrib.auth.hashers import check_password, make_password
from django.utils import timezone

from electricity.services import (
    get_contract_charge_for_period,
    get_contract_periods,
    period_concept,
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


def _reading_at(room_id: str, d: date) -> float | None:
    value = calculate_readings_by_room_and_date(room_id, d)
    if value is None:
        return None
    return round(float(value), 1)


def get_contract_electricity_history(contract) -> dict:
    """
    История электричества по договору: показания счётчика (начальное на дату заезда,
    на конец каждого расчётного периода, текущее) и начисления/потребление за каждый период.
    Периоды привязаны к дате заезда (см. electricity/services.get_contract_periods).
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

    for period_start, period_end in get_contract_periods(contract, today):
        reading_start = _reading_at(room_id, period_start)
        reading_end = _reading_at(room_id, period_end)
        charge = get_contract_charge_for_period(contract, period_start, period_end)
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
        concept = period_concept(period_start, period_end)
        paid = Payment.objects.filter(contract=contract, type='Ele', concept=concept)
        result.append({
            'period_start': period_start.isoformat(),
            'period_end': period_end.isoformat(),
            'reading_start': reading_start,
            'reading_end': reading_end,
            'consumption': consumption,
            'limit': limit,
            'tariff_price': float(tariff_price) if tariff_price is not None else None,
            'amount': amount,
            'paid': paid.exists(),
            'paid_amount': sum(p.total for p in paid),
        })

    return {'initial_reading': initial_reading, 'current_reading': current_reading, 'results': result}
