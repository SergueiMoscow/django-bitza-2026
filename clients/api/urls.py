from django.urls import path

from .views import (
    ClientLoginView,
    ClientMeView,
    ClientContractsView,
    ClientContractPaymentsView,
    ClientContractElectricityView,
    ClientChangePasswordView,
)

app_name = 'clients_api'

urlpatterns = [
    path('login/', ClientLoginView.as_view(), name='client-login'),
    path('me/', ClientMeView.as_view(), name='client-me'),
    path('contracts/', ClientContractsView.as_view(), name='client-contracts'),
    path('contracts/<str:number>/payments/', ClientContractPaymentsView.as_view(), name='client-contract-payments'),
    path('contracts/<str:number>/electricity/', ClientContractElectricityView.as_view(), name='client-contract-electricity'),
    path('change-password/', ClientChangePasswordView.as_view(), name='client-change-password'),
]
