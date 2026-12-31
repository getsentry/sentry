# Please do not use
#     from __future__ import annotations
# in modules such as this one where hybrid cloud data models or service classes are
# defined, because we want to reflect on type annotations and avoid forward references.


from django.db import IntegrityError, router, transaction

from sentry.hybridcloud.models.outbox import outbox_context
from sentry.hybridcloud.services.organizationmember_mapping import (
    OrganizationMemberMappingService,
    RpcOrganizationMemberMapping,
    RpcOrganizationMemberMappingUpdate,
)
from sentry.hybridcloud.services.organizationmember_mapping.serial import (
    serialize_org_member_mapping,
)
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apiauthorizationorganization import ApiAuthorizationOrganization
from sentry.models.apitoken import ApiToken
from sentry.models.apitokenorganization import ApiTokenOrganization
from sentry.models.organizationmembermapping import OrganizationMemberMapping
from sentry.users.models.user import User


def _remove_organization_from_tokens(mapping: OrganizationMemberMapping, user_id: int) -> None:
    """Take the organization away from the tokens and applications of a member who leaves it."""
    organization_id = mapping.organization_id
    with outbox_context(transaction.atomic(using=router.db_for_write(ApiToken)), flush=False):
        # Wait for edits that are adding the organization, so that it is found here. They lock
        # the membership first too.
        list(
            OrganizationMemberMapping.objects.select_for_update()
            .filter(id=mapping.id)
            .values_list("id")
        )
        # After an account merge, the user can have another membership here.
        if (
            OrganizationMemberMapping.objects.filter(
                organization_id=organization_id, user_id=user_id
            )
            .exclude(id=mapping.id)
            .exists()
        ):
            return

        tokens = list(
            ApiToken.objects.filter(
                user_id=user_id, apitokenorganization__organization_id=organization_id
            )
        )
        # The lock waits for tokens that are being issued, so that they are found here.
        for authorization in (
            ApiAuthorization.objects.select_for_update(of=("self",))
            .filter(user_id=user_id, apiauthorizationorganization__organization_id=organization_id)
            .order_by("id")
        ):
            tokens.extend(authorization.get_tokens())

        ApiTokenOrganization.objects.filter(
            api_token__user_id=user_id, organization_id=organization_id
        ).delete()
        ApiAuthorizationOrganization.objects.filter(
            api_authorization__user_id=user_id, organization_id=organization_id
        ).delete()
        for token in tokens:
            for outbox in token.outboxes_for_update():
                outbox.save()


class DatabaseBackedOrganizationMemberMappingService(OrganizationMemberMappingService):
    def upsert_mapping(
        self,
        *,
        organization_id: int,
        organizationmember_id: int,
        mapping: RpcOrganizationMemberMappingUpdate,
    ) -> RpcOrganizationMemberMapping:
        def apply_update(orm_mapping: OrganizationMemberMapping) -> None:
            adding_user = not orm_mapping.user_id and mapping.user_id is not None
            if orm_mapping.user_id is not None and orm_mapping.user_id != mapping.user_id:
                # A member removed for missing 2FA stays as a pending invite without a user.
                _remove_organization_from_tokens(orm_mapping, orm_mapping.user_id)
            orm_mapping.role = mapping.role
            setattr(orm_mapping, "user_id", mapping.user_id)
            orm_mapping.email = mapping.email
            setattr(orm_mapping, "inviter_id", mapping.inviter_id)
            orm_mapping.invite_status = mapping.invite_status
            orm_mapping.organizationmember_id = organizationmember_id
            orm_mapping.save()

            if adding_user:
                try:
                    user = orm_mapping.user
                except User.DoesNotExist:
                    return
                if user is not None:
                    for outbox in user.outboxes_for_update():
                        outbox.save()

        orm_mapping: OrganizationMemberMapping = OrganizationMemberMapping(
            organization_id=organization_id
        )

        try:
            with outbox_context(
                transaction.atomic(using=router.db_for_write(OrganizationMemberMapping)),
                flush=False,
            ):
                found_mapping = self._find_organization_member(
                    organization_id=organization_id,
                    organizationmember_id=organizationmember_id,
                )
                if found_mapping is not None:
                    orm_mapping = found_mapping

                apply_update(orm_mapping)
                return serialize_org_member_mapping(orm_mapping)
        except IntegrityError as e:
            # Stale user id, which will happen if a cascading deletion on the user has not reached the cell.
            # This is "safe" since the upsert here should be a no-op.
            if "fk_auth_user" in str(e):
                if "inviter_id" in str(e):
                    mapping.inviter_id = None
                else:
                    mapping.user_id = None
            else:
                existing = self._find_organization_member(
                    organization_id=organization_id,
                    organizationmember_id=organizationmember_id,
                )

                if existing is None:
                    raise
                else:
                    orm_mapping = existing

            with outbox_context(
                transaction.atomic(using=router.db_for_write(OrganizationMemberMapping)),
                flush=False,
            ):
                apply_update(orm_mapping)

        return serialize_org_member_mapping(orm_mapping)

    def _find_organization_member(
        self,
        organization_id: int,
        organizationmember_id: int,
    ) -> OrganizationMemberMapping | None:
        return OrganizationMemberMapping.objects.filter(
            organization_id=organization_id, organizationmember_id=organizationmember_id
        ).first()  # noqa: S035

    def delete(
        self,
        *,
        organization_id: int,
        organizationmember_id: int,
    ) -> None:
        # One transaction, so that no token gets the organization after it was taken away.
        with outbox_context(
            transaction.atomic(using=router.db_for_write(OrganizationMemberMapping)), flush=False
        ):
            org_member_map = self._find_organization_member(
                organization_id=organization_id,
                organizationmember_id=organizationmember_id,
            )
            if org_member_map is None:
                return
            if org_member_map.user_id is not None:
                # Otherwise the user's tokens would work here again if they rejoin.
                _remove_organization_from_tokens(org_member_map, org_member_map.user_id)
            org_member_map.delete()
