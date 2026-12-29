from django.utils.translation import gettext_lazy as _
from rest_framework import authentication, exceptions
from rest_framework_simplejwt.exceptions import TokenError

from rent.models import Contact
from .tokens import ClientAccessToken


class ClientAuthentication(authentication.BaseAuthentication):
    """
    Аутентификация клиента кабинета по `Authorization: Bearer <client_access>`.
    Разрешает только `ClientAccessToken` — персонал-токен (тип `access`) сюда не
    проходит (verify_token_type). Возвращает (contact, token).
    """

    www_authenticate_realm = 'api'

    def authenticate(self, request):
        header = request.META.get('HTTP_AUTHORIZATION')
        if not header:
            return None
        if isinstance(header, str):
            header = header.encode('iso-8859-1')

        parts = header.split()
        if len(parts) == 0:
            return None
        if parts[0] not in (b'Bearer', 'Bearer'):
            return None
        if len(parts) != 2:
            raise exceptions.AuthenticationFailed(
                _('Authorization header must contain two space-delimited values'),
                code='bad_authorization_header',
            )

        try:
            token = ClientAccessToken(parts[1])
        except TokenError:
            raise exceptions.AuthenticationFailed(
                _('Недействительный или просроченный токен. Войдите заново.'),
                code='invalid_token',
            )

        client_id = token.get('client_id')
        token_version = token.get('token_version')
        if client_id is None or token_version is None:
            raise exceptions.AuthenticationFailed(
                _('Invalid client token'), code='invalid_token'
            )
        try:
            contact = Contact.objects.get(id=client_id, token_version=token_version)
        except Contact.DoesNotExist:
            raise exceptions.AuthenticationFailed(
                _('Клиент не найден или пароль был изменён. Войдите заново.'),
                code='client_not_found',
            )
        return (contact, token)

    def authenticate_header(self, request):
        return f'Bearer realm="{self.www_authenticate_realm}"'
