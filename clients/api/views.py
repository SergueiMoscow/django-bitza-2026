from rest_framework import status
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from rent.models import Contract, Payment

from .serializers import (
    ClientLoginSerializer,
    ClientChangePasswordSerializer,
    ClientContactSerializer,
    ClientContractSerializer,
    ClientPaymentSerializer,
)
from ..authentication import ClientAuthentication
from ..permissions import IsClient
from ..services import (
    LOGIN_ERRORS,
    find_client_by_phone_and_password,
    verify_client_password,
    change_client_password,
    get_contract_electricity_history,
)
from ..tokens import ClientAccessToken


class ClientLoginView(APIView):
    """Вход по телефону + паролю (серия+номер паспорта). Выдаёт клиентский access-токен."""

    authentication_classes = []
    permission_classes = []

    def post(self, request):
        serializer = ClientLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        phone = serializer.validated_data['phone']
        password = serializer.validated_data['password']
        contact, error = find_client_by_phone_and_password(phone, password)
        if contact is None:
            return Response({'detail': LOGIN_ERRORS[error]}, status=status.HTTP_400_BAD_REQUEST)
        token = ClientAccessToken.for_client(contact)
        return Response({
            'access': str(token),
            'contact': ClientContactSerializer(contact).data,
        })


class ClientMeView(APIView):
    authentication_classes = [ClientAuthentication]
    permission_classes = [IsClient]

    def get(self, request):
        return Response(ClientContactSerializer(request.user).data)


class ClientContractsView(APIView):
    authentication_classes = [ClientAuthentication]
    permission_classes = [IsClient]

    def get(self, request):
        contracts = Contract.objects.filter(contact=request.user, status='A').select_related('room')
        return Response(ClientContractSerializer(contracts, many=True).data)


class ClientContractPaymentsView(APIView):
    authentication_classes = [ClientAuthentication]
    permission_classes = [IsClient]

    def get(self, request, number):
        contract = get_object_or_404(Contract, number=number, contact=request.user)
        payments = Payment.objects.filter(
            contract=contract, type__in=['Alq', 'Ele'],
        ).order_by('-date', '-time')
        return Response(ClientPaymentSerializer(payments, many=True).data)


class ClientContractElectricityView(APIView):
    authentication_classes = [ClientAuthentication]
    permission_classes = [IsClient]

    def get(self, request, number):
        contract = get_object_or_404(Contract, number=number, contact=request.user)
        data = get_contract_electricity_history(contract)
        data['contract'] = number
        return Response(data)


class ClientChangePasswordView(APIView):
    authentication_classes = [ClientAuthentication]
    permission_classes = [IsClient]

    def post(self, request):
        serializer = ClientChangePasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        old_password = serializer.validated_data['old_password']
        new_password = serializer.validated_data['new_password']
        if not verify_client_password(request.user, old_password):
            return Response(
                {'detail': 'Текущий пароль указан неверно.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        change_client_password(request.user, new_password)
        return Response({'detail': 'Пароль изменён. Войдите заново.'})
