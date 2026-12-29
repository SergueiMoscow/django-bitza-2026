import re

from django.db import migrations


def normalize_phone(value):
    if not value:
        return None
    digits = re.sub(r'\D', '', value)
    if not digits:
        return None
    if len(digits) == 10:
        digits = '7' + digits
    elif len(digits) == 11 and digits[0] in ('7', '8'):
        digits = '7' + digits[1:]
    else:
        return digits
    return '+7' + digits[1:]


def normalize_phones(apps, schema_editor):
    Contact = apps.get_model('rent', 'Contact')
    for contact in Contact.objects.exclude(phone__isnull=True).exclude(phone='').iterator():
        normalized = normalize_phone(contact.phone)
        if normalized is not None and normalized != contact.phone:
            contact.phone = normalized
            contact.save(update_fields=['phone'])


def reverse_normalize_phones(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('rent', '0019_contact_client_password_hash_contact_token_version'),
    ]

    operations = [
        migrations.RunPython(normalize_phones, reverse_normalize_phones),
    ]
