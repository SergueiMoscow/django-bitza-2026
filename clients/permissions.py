from rest_framework.permissions import BasePermission

from rent.models import Contact


class IsClient(BasePermission):
    """Разрешает доступ только аутентифицированному клиенту кабинета (Contact)."""

    def has_permission(self, request, view):
        return bool(request.user and isinstance(request.user, Contact))
