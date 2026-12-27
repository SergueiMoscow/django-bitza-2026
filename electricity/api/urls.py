from django.urls import path
from .views import RoomLatestReadingListView, MeterReadingBulkCreateView, RoomsConsumptionView, LatestReadingUpdateView, \
    ElectricityTariffListCreateView, ElectricityTariffDestroyView, \
    ElectricityFreeLimitListCreateView, ElectricityFreeLimitDestroyView, \
    MonthChargesView, ElectricityPaymentCreateView

app_name = 'electricity_api'

urlpatterns = [
    path('latest/', RoomLatestReadingListView.as_view(), name='latest-readings'),
    path('latest/<str:room_id>/', LatestReadingUpdateView.as_view(), name='update-latest-reading'),
    path('add/', MeterReadingBulkCreateView.as_view(), name='add-readings'),
    path('consumption/', RoomsConsumptionView.as_view(), name='electric-consumption'),
    path('tariffs/', ElectricityTariffListCreateView.as_view(), name='tariffs'),
    path('tariffs/<int:pk>/', ElectricityTariffDestroyView.as_view(), name='tariff-delete'),
    path('limits/', ElectricityFreeLimitListCreateView.as_view(), name='free-limits'),
    path('limits/<int:pk>/', ElectricityFreeLimitDestroyView.as_view(), name='free-limit-delete'),
    path('charges/', MonthChargesView.as_view(), name='month-charges'),
    path('charges/pay/', ElectricityPaymentCreateView.as_view(), name='pay-month-charge'),
]
