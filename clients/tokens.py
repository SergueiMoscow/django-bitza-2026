from datetime import timedelta

from django.conf import settings
from rest_framework_simplejwt.tokens import AccessToken


class ClientAccessToken(AccessToken):
    """
    Токен для личного кабинета арендатора. Отличается от персонал-токена типом
    `client_access` (против `access`), поэтому они не пересекаются. Несёт claim
    `client_id` (pk Contact) и `token_version` — инкрементируется при смене пароля
    и обесценивает ранее выданные токены.
    """

    token_type = 'client_access'
    lifetime = timedelta(days=settings.CLIENT_ACCESS_TOKEN_LIFETIME_DAYS)

    @classmethod
    def for_client(cls, contact):
        token = cls()
        token['client_id'] = contact.id
        token['token_version'] = contact.token_version
        return token
