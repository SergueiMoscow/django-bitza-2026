from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP

from dateutil.relativedelta import relativedelta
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


def get_contract_periods(contract: Contract, today: date | None = None) -> list[tuple[date, date]]:
    """
    Расчётные периоды договора, привязанные к дате заезда: [заезд, +1 месяц],
    [+1 месяц, +2 месяца], и т.д. Последний период обрезается датой выезда и сегодняшним днём.
    Границы — полдень соответствующих дат.
    """
    today = today or timezone.localdate()
    periods: list[tuple[date, date]] = []
    start = contract.date_begin
    while start <= today:
        end = start + relativedelta(months=1)
        if contract.date_end and end > contract.date_end:
            end = contract.date_end
        if end > today:
            end = today
        if start >= end:
            break
        periods.append((start, end))
        if end >= today or (contract.date_end and end >= contract.date_end):
            break
        start = end
    return periods


def period_concept(period_start: date, period_end: date) -> str:
    return f'Электричество за {period_start:%d.%m.%Y}–{period_end:%d.%m.%Y}'


def get_contract_charge_for_period(contract: Contract, period_start: date, period_end: date) -> dict | None:
    """
    Начисление за электричество по договору за расчётный период [period_start, period_end].
    Границы периода — полдень (показания Zigbee снимаются в полдень).
    Лимит — полный месячный, без пропорций. При превышении оплачивается всё потребление
    по тарифу, действующему на конец периода (целиком на весь объём).
    None — договор не подлежит расчёту (нет счётчика/лимита или период пуст).
    """
    if contract.free_kwt_limit is None or contract.room.type_watt_counter not in ('M', 'A'):
        return None
    if period_start >= period_end:
        return None
    consumption = get_room_consumption(contract.room.shortname, period_start, period_end)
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
        'date_begin': period_start,
        'date_end': period_end,
        'consumption': round(float(consumption), 1),
        'limit': contract.free_kwt_limit,
        'tariff_price': tariff.price if tariff else None,
        'amount': amount,
    }


def get_current_period_charges(today: date | None = None) -> list[dict]:
    """Начисления за текущий расчётный период по всем активным договорам с лимитом."""
    today = today or timezone.localdate()
    result = []
    contracts = Contract.objects.filter(
        status='A', free_kwt_limit__isnull=False,
    ).select_related('room', 'contact')
    for contract in contracts:
        periods = get_contract_periods(contract, today)
        if not periods:
            continue
        period_start, period_end = periods[-1]
        charge = get_contract_charge_for_period(contract, period_start, period_end)
        if charge is None:
            continue
        concept = period_concept(period_start, period_end)
        paid_payments = Payment.objects.filter(type='Ele', contract=contract, concept=concept)
        charge['paid'] = paid_payments.exists()
        charge['paid_amount'] = sum(p.total for p in paid_payments)
        contact = contract.contact
        charge['contact_name'] = (
            f'{contact.surname or ""} {contact.name or ""}'.strip() or None
        ) if contact else None
        result.append(charge)
    return sorted(result, key=lambda c: c['room'])


def create_electricity_payment(contract: Contract, user: User,
                               bank_account: str | None = None, payment_date: date | None = None) -> Payment:
    """
    Фиксация оплаты электричества за текущий расчётный период. Сумма пересчитывается
    на момент оплаты, а не берётся из запроса. Повторная оплата того же периода отклоняется.
    """
    today = timezone.localdate()
    periods = get_contract_periods(contract, today)
    if not periods:
        raise ValueError('Нет расчётного периода для оплаты')
    period_start, period_end = periods[-1]
    charge = get_contract_charge_for_period(contract, period_start, period_end)
    if charge is None or charge['tariff_price'] is None:
        raise ValueError('Начисление не рассчитано: нет счётчика, лимита или тарифа на конец периода')
    if not charge['amount']:
        raise ValueError('За этот период начислений нет — потребление не превысило лимит')
    concept = period_concept(period_start, period_end)
    if Payment.objects.filter(type='Ele', contract=contract, concept=concept).exists():
        raise ValueError('Электричество за этот период уже оплачено')
    return Payment.objects.create(
        type='Ele',
        contract=contract,
        room=contract.room,
        date=payment_date or today,
        amount=charge['amount'],
        discount=0,
        total=charge['amount'],
        book_account='+',
        bank_account=bank_account,
        concept=concept,
        user=user if user and user.is_authenticated else None,
    )
