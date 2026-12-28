import itertools
import logging
from collections.abc import Iterable

from django.db import router, transaction
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import control_silo_endpoint
from sentry.api.helpers.token_organizations import get_request_organization_ids
from sentry.api.serializers import serialize
from sentry.auth.principal import require_user
from sentry.integrations.services.github_copilot_identity import github_copilot_identity_service
from sentry.models.authidentity import AuthIdentity
from sentry.users.api.bases.user import UserAndStaffPermission, UserEndpoint
from sentry.users.api.serializers.user_identity_config import (
    GITHUB_COPILOT_IDENTITY,
    Status,
    UserIdentityConfig,
    UserIdentityConfigSerializer,
    supports_login,
)
from sentry.users.models.identity import Identity
from sentry.users.models.user import User
from social_auth.models import UserSocialAuth

logger = logging.getLogger(__name__)


def get_identities(request: Request, user: User) -> Iterable[UserIdentityConfig]:
    """Get objects representing all of a user's identities that the request can access.

    Fetch the identity-related objects from the database and set
    their associated statuses. This function is responsible for
    setting the status because it depends on the user state and the
    full set of available identities.
    """

    has_password = user.has_usable_password()
    global_identity_objs = list(Identity.objects.filter(user=user))
    global_login_id_count = sum(1 for obj in global_identity_objs if supports_login(obj))

    def get_global_identity_status(obj: Identity) -> Status:
        if not supports_login(obj):
            return Status.CAN_DISCONNECT

        # Allow global login IDs to be deleted if the user has a
        # password or at least one other login ID to fall back on.
        # AuthIdentities don't count, because we don't want to risk
        # the user getting locked out of their profile if they're
        # kicked from the organization.
        return (
            Status.CAN_DISCONNECT
            if has_password or global_login_id_count > 1
            else Status.NEEDED_FOR_GLOBAL_AUTH
        )

    def get_org_identity_status(obj: AuthIdentity) -> Status:
        if not obj.auth_provider.flags.allow_unlinked:
            return Status.NEEDED_FOR_ORG_AUTH
        elif has_password or global_login_id_count > 0:
            return Status.CAN_DISCONNECT
        else:
            # Assume the user has only this AuthIdentity as their
            # means of logging in. (They might actually have two or
            # more from non-SSO-requiring orgs, but that's so rare
            # and weird that we don't care.)
            return Status.NEEDED_FOR_GLOBAL_AUTH

    social_identities = (
        UserIdentityConfig.wrap(obj, Status.CAN_DISCONNECT)
        for obj in UserSocialAuth.objects.filter(user=user)
    )
    global_identities = (
        UserIdentityConfig.wrap(obj, get_global_identity_status(obj))
        for obj in global_identity_objs
    )
    org_identity_objs = AuthIdentity.objects.filter(user=user).select_related()
    organization_ids = get_request_organization_ids(request)
    if organization_ids is not None:
        org_identity_objs = org_identity_objs.filter(
            auth_provider__organization_id__in=organization_ids
        )
    org_identities = (
        UserIdentityConfig.wrap(obj, get_org_identity_status(obj)) for obj in org_identity_objs
    )

    github_copilot_identities: list[UserIdentityConfig] = []
    try:
        gh_identity = github_copilot_identity_service.get_one_or_none(filter={"user_id": user.id})
        if gh_identity:
            github_copilot_identities.append(
                UserIdentityConfig.wrap_github_copilot(gh_identity, Status.CAN_DISCONNECT)
            )
    except Exception:
        logger.warning(
            "github_copilot_identity.fetch_failed",
            extra={"user_id": user.id},
            exc_info=True,
        )

    return itertools.chain(
        social_identities, global_identities, org_identities, github_copilot_identities
    )


@control_silo_endpoint
class UserIdentityConfigEndpoint(UserEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }

    permission_classes = (UserAndStaffPermission,)

    def get(self, request: Request, user: User) -> Response:
        """
        Retrieve all of a user's SocialIdentity, Identity, and AuthIdentity values
        ``````````````````````````````````````````````````````````````````````````

        :pparam string user ID: user ID, or 'me'
        :auth: required
        """

        identities = list(get_identities(request, user))
        return Response(serialize(identities, serializer=UserIdentityConfigSerializer()))


@control_silo_endpoint
class UserIdentityConfigDetailsEndpoint(UserEndpoint):
    publish_status = {
        "DELETE": ApiPublishStatus.PRIVATE,
        "GET": ApiPublishStatus.PRIVATE,
    }

    permission_classes = (UserAndStaffPermission,)

    @staticmethod
    def _get_identity(
        request: Request, user: User, category: str, identity_id: str
    ) -> UserIdentityConfig | None:
        identity_int = int(identity_id)

        # This fetches and iterates over all the user's identities.
        # If needed, we could optimize to look directly for the one
        # object, but we would still need to examine the full set of
        # Identity objects in order to correctly set the status.
        for identity in get_identities(request, user):
            if identity.category == category and identity.id == identity_int:
                return identity
        return None

    def get(self, request: Request, user: User, category: str, identity_id: str) -> Response:
        identity = self._get_identity(request, user, category, identity_id)
        if identity:
            return Response(serialize(identity, serializer=UserIdentityConfigSerializer()))
        else:
            return Response(status=status.HTTP_404_NOT_FOUND)

    def delete(self, request: Request, user: User, category: str, identity_id: str) -> Response:
        if category == GITHUB_COPILOT_IDENTITY:
            identity = self._get_identity(request, user, category, identity_id)
            if not identity:
                return Response(status=status.HTTP_404_NOT_FOUND)
            if identity.status != Status.CAN_DISCONNECT:
                return Response(status=status.HTTP_403_FORBIDDEN)

            deleted = github_copilot_identity_service.delete(
                identity_id=int(identity_id), user_id=user.id
            )
            if not deleted:
                return Response(status=status.HTTP_404_NOT_FOUND)
            self._invalidate_sessions(request, user)
            return Response(status=status.HTTP_204_NO_CONTENT)

        with transaction.atomic(using=router.db_for_write(Identity)):
            identity = self._get_identity(request, user, category, identity_id)
            if not identity:
                # Returns 404 even if the ID exists but belongs to
                # another user. In that case, 403 would also be
                # appropriate, but 404 is fine or even preferable.
                return Response(status=status.HTTP_404_NOT_FOUND)
            if identity.status != Status.CAN_DISCONNECT:
                return Response(status=status.HTTP_403_FORBIDDEN)

            model_type = identity.get_model_type_for_category()
            model_type.objects.get(id=int(identity_id)).delete()

        self._invalidate_sessions(request, user)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @staticmethod
    def _invalidate_sessions(request: Request, user: User) -> None:
        """Invalidate all sessions for the user whose identity was removed.

        If the requesting user is the same as the target user, keep
        the current session alive. Otherwise invalidate all sessions.
        """
        if require_user(request).id == user.id:
            user.refresh_session_nonce(request._request)
        else:
            user.refresh_session_nonce()
        user.save(update_fields=["session_nonce"])
