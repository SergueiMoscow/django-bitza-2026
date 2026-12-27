from rest_framework import serializers
from django.utils import timezone

from electricity.models import MeterReading, ElectricityTariff, ElectricityFreeLimit
from rent.models import Room


class RoomLatestReadingSerializer(serializers.ModelSerializer):
    date = serializers.DateField()
    kwt_count = serializers.DecimalField(max_digits=10, decimal_places=1)

    class Meta:
        model = Room
        fields = ['shortname', 'name', 'date', 'kwt_count']


class MeterReadingCreateSerializer(serializers.Serializer):
    room = serializers.CharField(max_length=5)
    kwt_count = serializers.DecimalField(max_digits=10, decimal_places=1)

    def validate_room(self, value):
        try:
            room = Room.objects.get(shortname=value)
        except Room.DoesNotExist:
            raise serializers.ValidationError(f"Комната с shortname '{value}' не существует.")
        return value

    def create(self, validated_data):
        room_shortname = validated_data['room']
        kwt_count = validated_data['kwt_count']
        date_today = timezone.now().date()

        room = Room.objects.get(shortname=room_shortname)
        user = self.context['request'].user

        # Проверяем, существует ли уже запись на сегодняшнюю дату
        meter_reading, created = MeterReading.objects.update_or_create(
            room=room,
            date=date_today,
            defaults={'kwt_count': kwt_count, 'user': user}
        )
        return meter_reading


class LatestReadingUpdateSerializer(serializers.Serializer):
    """
    Исправление последнего показания комнаты (опечатка при вводе).
    Редактировать можно только самую свежую запись — более старые уже участвовали
    в расчётах потребления, и их правка задним числом не предусмотрена.
    """
    kwt_count = serializers.DecimalField(max_digits=10, decimal_places=1, min_value=0)
    date = serializers.DateField(required=False)

    def validate(self, attrs):
        reading: MeterReading = self.instance
        previous = (
            MeterReading.objects.filter(room=reading.room, date__lt=reading.date)
            .order_by('-date')
            .first()
        )
        new_date = attrs.get('date', reading.date)
        if new_date > timezone.now().date():
            raise serializers.ValidationError({'date': 'Дата не может быть в будущем.'})
        if previous:
            if new_date <= previous.date:
                raise serializers.ValidationError(
                    {'date': f'Дата должна быть позже предыдущего показания ({previous.date:%d.%m.%Y}).'}
                )
            if attrs['kwt_count'] < previous.kwt_count:
                raise serializers.ValidationError(
                    {'kwt_count': f'Показания не могут быть меньше предыдущих ({previous.kwt_count}).'}
                )
        return attrs

    def update(self, instance, validated_data):
        instance.kwt_count = validated_data['kwt_count']
        instance.date = validated_data.get('date', instance.date)
        instance.user = self.context['request'].user
        instance.save()
        return instance


class RoomConsumptionSerializer(serializers.Serializer):
    room = serializers.CharField()
    consumption = serializers.FloatField()
    color = serializers.CharField()


class ConsumptionResponseSerializer(serializers.Serializer):
    date_begin = serializers.DateField()
    date_end = serializers.DateField()
    results = RoomConsumptionSerializer(many=True)


class ElectricityTariffSerializer(serializers.ModelSerializer):
    class Meta:
        model = ElectricityTariff
        fields = ['id', 'date_begin', 'price']


class ElectricityFreeLimitSerializer(serializers.ModelSerializer):
    class Meta:
        model = ElectricityFreeLimit
        fields = ['id', 'date_begin', 'limit_with_washing_machine', 'limit_without_washing_machine']

    def validate(self, attrs):
        if attrs.get('limit_with_washing_machine', 0) < attrs.get('limit_without_washing_machine', 0):
            raise serializers.ValidationError(
                'Лимит со стиральной машиной не может быть меньше лимита без неё.'
            )
        return attrs


class MonthParamSerializer(serializers.Serializer):
    month = serializers.RegexField(r'^\d{4}-(0[1-9]|1[0-2])$')

    def validated_month(self) -> tuple[int, int]:
        year, month = self.validated_data['month'].split('-')
        return int(year), int(month)


class ElectricityPaymentCreateSerializer(serializers.Serializer):
    contract = serializers.CharField(max_length=20)
    month = serializers.RegexField(r'^\d{4}-(0[1-9]|1[0-2])$')
    bank_account = serializers.CharField(max_length=20, required=False, allow_blank=True, allow_null=True)
    date = serializers.DateField(required=False)
