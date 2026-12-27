from django.db import migrations


def create_form_2026(apps, schema_editor):
    ContractForm = apps.get_model('rent', 'ContractForm')
    ContractForm.objects.get_or_create(
        name='2026 Сушков',
        defaults={
            'description': '2026 Сушков + перс.данные + цена + электричество',
            'html_file': 'Dogovor_Arendy_Bitza_2026.html',
            'status': 'A',
        },
    )


def remove_form_2026(apps, schema_editor):
    ContractForm = apps.get_model('rent', 'ContractForm')
    ContractForm.objects.filter(name='2026 Сушков').delete()


class Migration(migrations.Migration):

    dependencies = [
        ('rent', '0016_expected_payments_exclude_electricity'),
    ]

    operations = [
        migrations.RunPython(create_form_2026, remove_form_2026),
    ]
