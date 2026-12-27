from datetime import timedelta, date

from django.utils import timezone
from rest_framework import generics, status
from rest_framework.generics import get_object_or_404
from django.db.models import Subquery, OuterRef, DateField, DecimalField
from django.db.models.functions import Coalesce
from rest_framework.request import Request
from rest_framework.response import Response
from django.db.models import Value, DecimalField
from rest_framework.status import HTTP_500_INTERNAL_SERVER_ERROR
from rest_framework.views import APIView

from rent.models import Room, Contract
from .serializers import RoomLatestReadingSerializer, MeterReadingCreateSerializer, ConsumptionResponseSerializer, \
    LatestReadingUpdateSerializer, ElectricityTariffSerializer, ElectricityFreeLimitSerializer, \
    MonthParamSerializer, ElectricityPaymentCreateSerializer
from ..models import MeterReading, ElectricityTariff, ElectricityFreeLimit
from ..services import get_all_rooms_consumption, get_month_charges, create_electricity_payment


class RoomLatestReadingListView(generics.ListAPIView):
    serializer_class = RoomLatestReadingSerializer

    def get_queryset(self):
        latest_readings = MeterReading.objects.filter(room=OuterRef('shortname')).order_by('-date')
        # Только ручные счётчики — автоматические (Zigbee) сюда не должны попадать,
        # у них показания подтягиваются отдельным импортом, а не вводятся руками.
        return Room.objects.filter(
            type_watt_counter='M'
        ).annotate(
            date=Subquery(latest_readings.values('date')[:1], output_field=DateField()),
            kwt_count=Coalesce(
                Subquery(latest_readings.values('kwt_count')[:1], output_field=DecimalField()),
                Value(0, output_field=DecimalField()),
                output_field=DecimalField()
            )
        )


class LatestReadingUpdateView(APIView):
    """
    PATCH: исправить последнее показание комнаты (kwt_count и, при необходимости, date).
    Только самая свежая запись комнаты — старые не редактируются.
    """
    def patch(self, request: Request, room_id: str):
        room = get_object_or_404(Room, pk=room_id, type_watt_counter='M')
        reading = MeterReading.objects.filter(room=room).order_by('-date').first()
        if reading is None:
            return Response({'detail': 'Для этой комнаты ещё нет показаний.'}, status=status.HTTP_404_NOT_FOUND)
        serializer = LatestReadingUpdateSerializer(reading, data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        reading = serializer.save()
        return Response({'shortname': room.shortname, 'date': reading.date, 'kwt_count': reading.kwt_count})


class MeterReadingBulkCreateView(generics.CreateAPIView):
    serializer_class = MeterReadingCreateSerializer

    def post(self, request, *args, **kwargs):
        if not isinstance(request.data, list):
            return Response({"detail": "Expected a list of items."}, status=status.HTTP_400_BAD_REQUEST)

        serializer = self.get_serializer(data=request.data, many=True)
        serializer.is_valid(raise_exception=True)
        meter_readings = serializer.save()
        return Response({"detail": "Meter readings processed successfully."}, status=status.HTTP_201_CREATED)

    def get_serializer_context(self):
        return {'request': self.request}


class RoomsConsumptionView(APIView):
    def get(self, request: Request, format=None):
        date_begin_str = request.query_params.get('date_begin')
        date_end_str = request.query_params.get('date_end')
        today = timezone.now().date()
        default_date_end = today
        default_date_begin = today - timedelta(days=30)

        try:
            if date_begin_str:
                date_begin = date.fromisoformat(date_begin_str)
            else:
                date_begin = default_date_begin
            if date_end_str:
                date_end = date.fromisoformat(date_end_str)
            else:
                date_end = default_date_end

        except ValueError:
            return Response(
                {'error': 'Неверный формат даты. Используйте YYYY-MM-DD.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            results = get_all_rooms_consumption(date_begin, date_end)
        except Exception as e:
            return Response(
                {'error': str(e)},
                status=HTTP_500_INTERNAL_SERVER_ERROR,
            )
        data = {
            'date_begin': date_begin,
            'date_end': date_end,
            'results': results,
        }
        serializer = ConsumptionResponseSerializer(data=data)
        if serializer.is_valid():
            return Response(serializer.data)
        else:
            return Response(serializer.errors, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class ElectricityTariffListCreateView(generics.ListCreateAPIView):
    queryset = ElectricityTariff.objects.all()
    serializer_class = ElectricityTariffSerializer


class ElectricityTariffDestroyView(generics.DestroyAPIView):
    queryset = ElectricityTariff.objects.all()
    serializer_class = ElectricityTariffSerializer


class ElectricityFreeLimitListCreateView(generics.ListCreateAPIView):
    queryset = ElectricityFreeLimit.objects.all()
    serializer_class = ElectricityFreeLimitSerializer


class ElectricityFreeLimitDestroyView(generics.DestroyAPIView):
    queryset = ElectricityFreeLimit.objects.all()
    serializer_class = ElectricityFreeLimitSerializer


class MonthChargesView(APIView):
    """Начисления за электричество по всем действующим договорам с лимитом за месяц (?month=YYYY-MM)."""

    def get(self, request: Request):
        month_str = request.query_params.get('month') or timezone.localdate().strftime('%Y-%m')
        serializer = MonthParamSerializer(data={'month': month_str})
        serializer.is_valid(raise_exception=True)
        year, month = serializer.validated_month()
        return Response({'month': month_str, 'results': get_month_charges(year, month)})


class ElectricityPaymentCreateView(APIView):
    """Фиксация оплаты электричества за месяц: сумма пересчитывается на сервере."""

    def post(self, request: Request):
        serializer = ElectricityPaymentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        contract = get_object_or_404(Contract, pk=serializer.validated_data['contract'])
        year, month = map(int, serializer.validated_data['month'].split('-'))
        try:
            payment = create_electricity_payment(
                contract, year, month, request.user,
                bank_account=serializer.validated_data.get('bank_account'),
                payment_date=serializer.validated_data.get('date'),
            )
        except ValueError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({
            'room': payment.room_id,
            'contract': payment.contract_id,
            'date': payment.date,
            'amount': payment.amount,
            'total': payment.total,
            'concept': payment.concept,
        }, status=status.HTTP_201_CREATED)
