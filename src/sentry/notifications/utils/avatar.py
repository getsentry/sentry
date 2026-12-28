from __future__ import annotations

from django.urls import reverse

from sentry.users.models.user import User
from sentry.users.models.user_avatar import UserAvatar
from sentry.users.services.user import RpcUser
from sentry.utils.http import absolute_uri


def get_user_avatar_url(user: User | RpcUser, size: int = 20) -> str:
    ident: str
    if isinstance(user, User):
        try:
            avatar = UserAvatar.objects.get(user=user)
            ident = avatar.ident
        except UserAvatar.DoesNotExist:
            return ""
    elif user.avatar:
        ident = user.avatar.ident
    else:
        return ""

    url = reverse("sentry-user-avatar-url", args=[ident])
    if size:
        url = f"{url}?s={int(size)}"
    return str(absolute_uri(url))
