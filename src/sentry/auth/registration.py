from datetime import timedelta

from django.contrib.auth.hashers import make_password
from django.db import router, transaction
from django.utils import timezone

from sentry.auth.email_verification import DEFAULT_MAX_AGE_MINUTES
from sentry.users.models.pending_user import PendingUser
from sentry.users.models.user import User
from sentry.users.models.useremail import UserEmail


def create_password_user(
    *, email: str, name: str, password: str, email_verified: bool = False
) -> User:
    user = User(username=email, email=email, name=name)
    user.set_password(password)
    return _save_user(user, email_verified=email_verified)


def create_pending_password_signup(
    *,
    email: str,
    name: str,
    password: str,
    organization_name: str = "",
    data_storage_location: str = "",
    subscribe: bool = False,
) -> PendingUser:
    expires_at = timezone.now() + timedelta(minutes=DEFAULT_MAX_AGE_MINUTES)
    with transaction.atomic(using=router.db_for_write(PendingUser)):
        # A replacement gets a fresh ID so sessions tied to the old record expire.
        PendingUser.objects.filter(email=email).delete()
        return PendingUser.objects.create(
            email=email,
            name=name,
            password=make_password(password),
            organization_name=organization_name,
            data_storage_location=data_storage_location,
            subscribe=subscribe,
            expires_at=expires_at,
        )


def get_pending_password_signup(*, pending_user_id: int, verified_email: str) -> PendingUser | None:
    return PendingUser.objects.get_or_none(
        id=pending_user_id, email=verified_email, expires_at__gt=timezone.now()
    )


def complete_pending_password_signup(*, email: str, name: str, password_hash: str) -> User:
    """Create the account and consume the pending record after email verification."""
    user = User(
        username=email,
        email=email,
        name=name,
        password=password_hash,
        last_password_change=timezone.now(),
        is_password_expired=False,
    )
    with transaction.atomic(using=router.db_for_write(User)):
        _save_user(user, email_verified=True)
        PendingUser.objects.filter(email=email).delete()

    return user


def _save_user(user: User, *, email_verified: bool) -> User:
    with transaction.atomic(using=router.db_for_write(User)):
        user.save()

        if email_verified:
            # The primary UserEmail is created by the User post-save signal.
            UserEmail.objects.filter(user=user, email=user.email).update(is_verified=True)

    return user
