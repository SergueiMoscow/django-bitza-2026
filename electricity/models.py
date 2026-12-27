from django.contrib.auth.models import User
from django.db import models

from rent.models import Room


class MeterReading(models.Model):
    date = models.DateField(
        verbose_name='Дата'
    )
    room = models.ForeignKey(
        Room,
        on_delete=models.PROTECT,
        related_name='readings',
        verbose_name='Комната'
    )
    kwt_count = models.DecimalField(
        max_digits=10,
        decimal_places=1,
        help_text='КВт',
        verbose_name='КВт',
        blank=False,
        null=False
    )
    user = models.ForeignKey(
        User,
        on_delete=models.DO_NOTHING,
        blank=True,
        null=True,
        default=0
    )
    created_at = models.DateField(
        verbose_name='Создан',
        auto_now_add=True,
        blank=True,
        null=True
    )
    updated_at = models.DateField(
        verbose_name='Обновлён',
        auto_now=True,
        blank=True,
        null=True
    )

    def __str__(self):
        return f"{self.room} - {self.date} - {self.kwt_count}"

    class Meta:
        unique_together = ('room', 'date')


class ElectricityTariff(models.Model):
    """Цена 1 кВт·ч. Тариф действует с date_begin до следующего по дате тарифа."""
    date_begin = models.DateField(
        unique=True,
        verbose_name='Дата начала',
    )
    price = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        verbose_name='Цена за 1 кВт·ч',
    )
    created_at = models.DateTimeField(
        verbose_name='Создано',
        auto_now_add=True,
        null=True,
    )
    updated_at = models.DateTimeField(
        verbose_name='Обновлено',
        auto_now=True,
        null=True,
    )

    class Meta:
        ordering = ['-date_begin']
        verbose_name = 'Тариф на электричество'
        verbose_name_plural = 'Тарифы на электричество'

    def __str__(self):
        return f'{self.date_begin}: {self.price} руб/кВт·ч'


class ElectricityFreeLimit(models.Model):
    """Бесплатный лимит кВт·ч в месяц. Запись действует с date_begin до следующей по дате."""
    date_begin = models.DateField(
        unique=True,
        verbose_name='Дата начала',
    )
    limit_with_washing_machine = models.IntegerField(
        verbose_name='Лимит со стиральной машиной',
    )
    limit_without_washing_machine = models.IntegerField(
        verbose_name='Лимит без стиральной машины',
    )
    created_at = models.DateTimeField(
        verbose_name='Создано',
        auto_now_add=True,
        null=True,
    )
    updated_at = models.DateTimeField(
        verbose_name='Обновлено',
        auto_now=True,
        null=True,
    )

    class Meta:
        ordering = ['-date_begin']
        verbose_name = 'Бесплатный лимит электричества'
        verbose_name_plural = 'Бесплатные лимиты электричества'

    def __str__(self):
        return f'{self.date_begin}: {self.limit_with_washing_machine}/{self.limit_without_washing_machine} кВт·ч'
