from datetime import date

from django.db import migrations


def create_initial_limits(apps, schema_editor):
    ElectricityFreeLimit = apps.get_model('electricity', 'ElectricityFreeLimit')
    ElectricityFreeLimit.objects.get_or_create(
        date_begin=date(2026, 12, 1),
        defaults={
            'limit_with_washing_machine': 120,
            'limit_without_washing_machine': 100,
        },
    )


def remove_initial_limits(apps, schema_editor):
    ElectricityFreeLimit = apps.get_model('electricity', 'ElectricityFreeLimit')
    ElectricityFreeLimit.objects.filter(
        date_begin=date(2026, 12, 1),
        limit_with_washing_machine=120,
        limit_without_washing_machine=100,
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('electricity', '0004_electricityfreelimit_electricitytariff'),
    ]

    operations = [
        migrations.RunPython(create_initial_limits, remove_initial_limits),
    ]
