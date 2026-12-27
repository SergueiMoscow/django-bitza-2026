from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP

from django.contrib.auth.models import User
from django.utils import timezone

from bitza.settings import NORM_MONTH_KWT
from rent.models import Room, Contract, Payment
from .models import MeterReading
from .repository import (
    get_rooms_with_watt_counter,
    get_rooms_for_input_readings,
    get_last_readings_by_room,
    get_last_reading_for_room,
    get_last_readings_by_room_and_date,
    get_next_readings_by_room_and_date,
    get_tariff_for_date,
)


def get_list_for_input_readings():
    """
    Получить список для ввода данных счётчика
    Комната для ввода показаний - первая без показаний на сегодня.
    Есть ли показания - has_readings
    """
    rooms = get_rooms_for_input_readings(date.today())
    return rooms


def get_readings_context(room: str | None = None) -> dict:
    """
    Подготавливает данные для обновления элементов (комнаты по цветам, текущие показания)
    """
    rooms = get_rooms_for_input_readings()
    rooms = [{'room': room.name, 'kwt_today': room.kwt_count} for room in rooms]
    if room:
        last_readings = get_last_readings_by_room(room)
        return {'room': room, 'date': datetime.today().strftime('%d.%m.%Y'), 'readings': last_readings, 'rooms': rooms}
    else:
        # Если всё заполнено, то возвращаем только rooms
        return {'rooms': rooms}


def save_readings(room: str, kwt_count: Decimal, user: User):
    # Проверить, чтобы последние показания были меньше, чем вносимые
    last_readings = get_last_readings_by_room(room=room, last_records=1)
    if len(last_readings) > 0:
        if last_readings[0]['kwt_count'] > float(kwt_count):
            raise ValueError('Показания не могут быть меньше, чем предыдущие')
    # Если запись есть - заменить
    last_reading = get_last_reading_for_room(room)
    if last_reading and last_reading.date == datetime.today().date():
        reading = last_reading
        reading.kwt_count = kwt_count
        reading.user = user
    else:
        reading = MeterReading(room_id=room, date=date.today(), kwt_count=kwt_count, user=user)
    reading.save()


def calculate_readings_by_room_and_date(room_id: str, date: date) -> float | None:
    readings_before = get_last_readings_by_room_and_date(room_id, date)
    if readings_before is None:
        # No data
        return None
    if readings_before.date == date:
        # Есть показания за запрашиваемый день
        return readings_before.kwt_count
    readings_after = get_next_readings_by_room_and_date(room_id=room_id, date=date)
    if readings_after.date == readings_before.date:
        # Дата дальше последнего показания (fallback вернул его же): экстраполируем
        # по среднесуточному расходу последнего интервала. Без этого конец окна
        # «обрезался» бы последним показанием и расход после него считался бы нулём.
        previous = MeterReading.objects.filter(
            room_id=room_id, date__lt=readings_before.date
        ).order_by('-date').first()
        if previous is None:
            return readings_before.kwt_count
        days = (readings_before.date - previous.date).days
        daily_average_consumption = (readings_before.kwt_count - previous.kwt_count) / days
        return readings_before.kwt_count + daily_average_consumption * (date - readings_before.date).days
    # Если есть до и после - вычисляем среднее на дату
    count_days_between_readings = readings_after.date - readings_before.date
    daily_average_consumption = (readings_after.kwt_count - readings_before.kwt_count) / count_days_between_readings.days
    result = readings_before.kwt_count + (daily_average_consumption * (date - readings_before.date).days)
    return result


def get_room_consumption(room_id, date_begin: date, date_end: date) -> float:
    start_readings = calculate_readings_by_room_and_date(room_id, date_begin)
    end_readings = calculate_readings_by_room_and_date(room_id, date_end)
    if start_readings is None or end_readings is None:
        return 0
    return end_readings - start_readings


def get_all_rooms_consumption(date_begin: date, date_end: date, sort_reverse: bool = True):
    rooms_with_watt_counters = get_rooms_with_watt_counter()
    norm_kwt = float(NORM_MONTH_KWT) / 30 * (date_end - date_begin).days
    result = []
    for room in rooms_with_watt_counters:
        room_consumption = get_room_consumption(room.shortname, date_begin, date_end)
        color = '#9BF5D099' if room_consumption <= norm_kwt else '#F59BD099'
        result.append({'room': room.shortname, 'consumption': room_consumption, 'color': color})
    sorted_result = sorted(result, key=lambda x: x['consumption'], reverse=sort_reverse)
    return sorted_result


def month_concept(year: int, month: int) -> str:
    return f'Электричество за {year:04d}-{month:02d}'


def get_contract_charge_for_month(contract: Contract, year: int, month: int) -> dict | None:
    """
    Начисление за электричество по договору за календарный месяц.
    Границы периода — полдень: полный месяц считается с 1-го числа месяца по 1-е число
    следующего (показания Zigbee снимаются в полдень). Период обрезается датами
    заезда/выезда и сегодняшним днём (будущее не считаем).
    Лимит — полный месячный, без пропорций. При превышении оплачивается всё потребление
    по тарифу, действующему на конец периода (целиком на весь объём).
    None — договор не подлежит расчёту (нет счётчика/лимита или период пуст).
    """
    if contract.free_kwt_limit is None or contract.room.type_watt_counter not in ('M', 'A'):
        return None
    month_start = date(year, month, 1)
    next_month_start = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    period_begin = max(month_start, contract.date_begin)
    period_end = min(next_month_start, timezone.localdate())
    if contract.date_end:
        period_end = min(period_end, contract.date_end)
    if period_begin > period_end:
        return None
    consumption = get_room_consumption(contract.room.shortname, period_begin, period_end)
    tariff = get_tariff_for_date(period_end)
    if tariff is None:
        amount = None
    elif consumption > contract.free_kwt_limit:
        # Payment.amount — целое число рублей, поэтому начисление округляем до рубля.
        amount = int((Decimal(str(consumption)) * tariff.price).to_integral_value(rounding=ROUND_HALF_UP))
    else:
        amount = 0
    return {
        'room': contract.room.shortname,
        'contract': contract.number,
        'date_begin': period_begin,
        'date_end': period_end,
        'consumption': round(float(consumption), 1),
        'limit': contract.free_kwt_limit,
        'tariff_price': tariff.price if tariff else None,
        'amount': amount,
    }


def get_month_charges(year: int, month: int) -> list[dict]:
    concept = month_concept(year, month)
    result = []
    contracts = Contract.objects.filter(
        status='A', free_kwt_limit__isnull=False,
    ).select_related('room', 'contact')
    for contract in contracts:
        charge = get_contract_charge_for_month(contract, year, month)
        if charge is None:
            continue
        paid_payments = Payment.objects.filter(type='Ele', contract=contract, concept=concept)
        charge['paid'] = paid_payments.exists()
        charge['paid_amount'] = sum(p.total for p in paid_payments)
        contact = contract.contact
        charge['contact_name'] = (
            f'{contact.surname or ""} {contact.name or ""}'.strip() or None
        ) if contact else None
        result.append(charge)
    return sorted(result, key=lambda c: c['room'])


def create_electricity_payment(contract: Contract, year: int, month: int, user: User,
                               bank_account: str | None = None, payment_date: date | None = None) -> Payment:
    """
    Фиксация оплаты электричества за месяц. Сумма пересчитывается на момент оплаты,
    а не берётся из запроса. Повторная оплата того же месяца отклоняется.
    """
    charge = get_contract_charge_for_month(contract, year, month)
    if charge is None or charge['tariff_price'] is None:
        raise ValueError('Начисление не рассчитано: нет счётчика, лимита или тарифа на конец периода')
    if not charge['amount']:
        raise ValueError('За этот месяц начислений нет — потребление не превысило лимит')
    concept = month_concept(year, month)
    if Payment.objects.filter(type='Ele', contract=contract, concept=concept).exists():
        raise ValueError('Электричество за этот месяц уже оплачено')
    return Payment.objects.create(
        type='Ele',
        contract=contract,
        room=contract.room,
        date=payment_date or timezone.localdate(),
        amount=charge['amount'],
        discount=0,
        total=charge['amount'],
        book_account='+',
        bank_account=bank_account,
        concept=concept,
        user=user if user and user.is_authenticated else None,
    )
