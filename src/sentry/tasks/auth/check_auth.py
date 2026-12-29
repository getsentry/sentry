from __future__ import annotations

import logging
from datetime import timedelta
from random import randrange

from django.db import router
from django.utils import timezone
from sentry_sdk import capture_exception

from sentry.auth import find_providers_requiring_refresh
from sentry.auth.exceptions import IdentityNotValid
from sentry.hybridcloud.models.outbox import outbox_context
from sentry.models.authidentity import AuthIdentity
from sentry.models.organizationmembermapping import OrganizationMemberMapping
from sentry.organizations.services.organization import RpcOrganizationMember, organization_service
from sentry.silo.base import SiloMode
from sentry.silo.safety import unguarded_write
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import auth_control_tasks
from sentry.utils import metrics
from sentry.utils.env import in_test_environment

logger = logging.getLogger("sentry.auth")

AUTH_CHECK_INTERVAL = 3600 * 24
AUTH_CHECK_SKEW = 3600 * 2


@instrumented_task(
    name="sentry.tasks.check_auth",
    namespace=auth_control_tasks,
    silo_mode=SiloMode.CONTROL,
)
def check_auth(chunk_size: int = 100, **kwargs: object) -> None:
    """
    Checks for batches of auth identities and schedules them to refresh in a batched job.
    That batched job can recursively trigger check_auth to continue processing auth identities if necessary.
    Updates last_synced as it schedules batches so that further calls generally select non overlapping batches.
    """
    # TODO(dcramer): we should remove identities if they've been inactivate
    # for a reasonable interval
    now = timezone.now()
    cutoff = now - timedelta(seconds=AUTH_CHECK_INTERVAL - randrange(AUTH_CHECK_SKEW))
    identity_ids_list = list(
        AuthIdentity.objects.using_replica()
        .filter(last_synced__lte=cutoff)
        .values_list("id", flat=True)[:chunk_size]
    )

    if identity_ids_list:
        with unguarded_write(router.db_for_write(AuthIdentity)):
            AuthIdentity.objects.filter(id__in=identity_ids_list).update(last_synced=now)
        check_auth_identities.apply_async(
            kwargs={"auth_identity_ids": identity_ids_list, "chunk_size": chunk_size},
            expires=AUTH_CHECK_INTERVAL - AUTH_CHECK_SKEW,
        )


# Deprecate after roll out
@instrumented_task(
    name="sentry.tasks.check_auth_identity",
    namespace=auth_control_tasks,
    silo_mode=SiloMode.CONTROL,
)
def check_auth_identity(auth_identity_id: int, **kwargs: object) -> None:
    check_single_auth_identity(auth_identity_id)


@instrumented_task(
    name="sentry.tasks.check_auth_identities",
    namespace=auth_control_tasks,
    processing_deadline_duration=90,
    silo_mode=SiloMode.CONTROL,
)
def check_auth_identities(
    auth_identity_id: int | None = None,
    auth_identity_ids: list[int] | None = None,
    chunk_size: int = 100,
    **kwargs: object,
) -> None:
    if auth_identity_ids is None and isinstance(auth_identity_id, int):
        auth_identity_ids = [auth_identity_id]

    if auth_identity_ids is not None:
        for ai_id in auth_identity_ids:
            try:
                check_single_auth_identity(ai_id)
            except Exception:
                capture_exception()
                if in_test_environment():
                    raise

    # Reschedule to search for more chunks to process.
    check_auth.apply_async(kwargs={"chunk_size": chunk_size})


def check_single_auth_identity(auth_identity_id: int) -> None:
    try:
        auth_identity = AuthIdentity.objects.get(id=auth_identity_id)
    except AuthIdentity.DoesNotExist:
        logger.warning("AuthIdentity(id=%s) does not exist", auth_identity_id)
        return

    auth_provider = auth_identity.auth_provider
    if auth_provider.provider not in find_providers_requiring_refresh():
        # This provider does not currently require refresh, don't bother working it.
        return

    om: RpcOrganizationMember | None = organization_service.check_membership_by_id(
        organization_id=auth_provider.organization_id, user_id=auth_identity.user_id
    )
    if om is None:
        logger.warning(
            "Removing invalid AuthIdentity(id=%s) due to no organization access", auth_identity_id
        )
        auth_identity.delete()
        return

    prev_is_valid = not getattr(om.flags, "sso:invalid")

    provider = auth_provider.get_provider()
    try:
        # Providers can save refreshed tokens; leave replicating them to the async drain too.
        with outbox_context(flush=False):
            provider.refresh_identity(auth_identity)
    except IdentityNotValid as exc:
        if prev_is_valid:
            logger.warning(
                "AuthIdentity(id=%s) notified as not valid: %s",
                auth_identity_id,
                str(exc),
                exc_info=True,
            )
            metrics.incr("auth.identities.invalidated", skip_internal=False)
        is_valid = False
    except Exception as exc:
        # We couldn't tell whether the identity is still valid. Leave the member flags and
        # last_verified alone, so that access ends if no check succeeds within a week.
        metrics.incr("auth.identities.refresh_error", skip_internal=False)
        logger.exception(
            "AuthIdentity(id=%s) returned an error during validation: %s",
            auth_identity_id,
            str(exc),
        )
        with outbox_context(flush=False):
            auth_identity.update(last_synced=timezone.now())
        return
    else:
        is_valid = True

    if getattr(om.flags, "sso:linked") != is_valid or prev_is_valid != is_valid:
        with unguarded_write(using=router.db_for_write(OrganizationMemberMapping)):
            # flags are not replicated, so it's ok not to create outboxes here.
            setattr(om.flags, "sso:linked", is_valid)
            setattr(om.flags, "sso:invalid", not is_valid)
            organization_service.update_membership_flags(organization_member=om)

    now = timezone.now()
    with outbox_context(flush=False):
        auth_identity.update(last_verified=now, last_synced=now)
