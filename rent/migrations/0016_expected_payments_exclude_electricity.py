from django.db import migrations

# Оплата электричества (type='Ele') привязывается к договору, но не должна уменьшать
# долг по аренде в сводке. Исключаем только новый тип, остальные платежи считаем как раньше.
# Определение view взято из rent/0001_initial (sum(total)), изменён только LEFT JOIN.

_VIEW_BODY = """
SELECT
    ((random() * (1000000000)::double precision))::integer AS id,
    contracts.number,
    to_char((contracts.date_begin)::timestamp with time zone, 'DD.MM.YYYY'::text) AS date_begin,
    contracts.room_id AS room,
    contracts.price,
    sum(payments.total) AS payed,
    age((CURRENT_DATE)::timestamp with time zone, (contracts.date_begin)::timestamp with time zone) AS diff,
    round(
        (
            (EXTRACT(years FROM age(now(), (contracts.date_begin)::timestamp with time zone)) * (12)::numeric)
            + EXTRACT(month FROM age(now(), (contracts.date_begin)::timestamp with time zone))
            + (EXTRACT(day FROM age(now(), (contracts.date_begin)::timestamp with time zone)) / 30.0)
        ), 1
    ) AS month_diff,
    round(
        COALESCE(
            (sum(payments.total) / (contracts.price)::numeric),
            (0)::numeric
        ), 1
    ) AS paid_months,
    round(
        (
            (
                (EXTRACT(year FROM age(now(), (contracts.date_begin)::timestamp with time zone)) * (12)::numeric)
                + EXTRACT(month FROM age(now(), (contracts.date_begin)::timestamp with time zone))
                + (EXTRACT(day FROM age(now(), (contracts.date_begin)::timestamp with time zone)) / 30.0)
            ) - COALESCE(
                (sum(payments.total) / (contracts.price)::numeric),
                (0)::numeric
            )
        ), 1
    ) AS debt_month,
    (
        round(
            (
                (
                    (EXTRACT(year FROM age(now(), (contracts.date_begin)::timestamp with time zone)) * (12)::numeric)
                    + EXTRACT(month FROM age(now(), (contracts.date_begin)::timestamp with time zone))
                    + (EXTRACT(day FROM age(now(), (contracts.date_begin)::timestamp with time zone)) / 30.0)
                ) - COALESCE(
                    (sum(payments.total) / (contracts.price)::numeric),
                    (0)::numeric
                )
            ), 1
        ) * (contracts.price)::numeric
    ) AS debt_rur,
    max(payments.date) AS last_payment_date
FROM
    rent_contract contracts
LEFT JOIN
    rent_payment payments ON (((contracts.number)::text = (payments.contract_id)::text){join_filter})
WHERE
    ((contracts.status)::text = 'A'::text)
GROUP BY
    contracts.number
ORDER BY
    (
        round(
            (
                (
                    (EXTRACT(year FROM age(now(), (contracts.date_begin)::timestamp with time zone)) * (12)::numeric)
                    + EXTRACT(month FROM age(now(), (contracts.date_begin)::timestamp with time zone))
                    + (EXTRACT(day FROM age(now(), (contracts.date_begin)::timestamp with time zone)) / 30.0)
                ) - COALESCE(
                    (sum(payments.total) / (contracts.price)::numeric),
                    (0)::numeric
                )
            ), 1
        ) * (contracts.price)::numeric
    ) DESC
"""


class Migration(migrations.Migration):

    dependencies = [
        ('rent', '0015_contract_free_kwt_limit_room_has_washing_machine_and_more'),
    ]

    operations = [
        migrations.RunSQL(
            sql='CREATE OR REPLACE VIEW expected_payments AS' + _VIEW_BODY.format(
                join_filter=" AND (payments.type IS DISTINCT FROM 'Ele')"
            ),
            reverse_sql='CREATE OR REPLACE VIEW expected_payments AS' + _VIEW_BODY.format(join_filter=''),
        ),
    ]
