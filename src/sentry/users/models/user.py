from __future__ import annotations

import logging
import secrets
from collections.abc import Iterable, Mapping
from string import ascii_letters, digits
from typing import Any, ClassVar

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser
from django.contrib.auth.models import UserManager as DjangoUserManager
from django.contrib.auth.signals import user_logged_out
from django.db import IntegrityError, models, router, transaction
from django.db.models import Subquery
from django.db.models.functions import Upper
from django.dispatch import receiver
from django.forms import model_to_dict
from django.http.request import HttpRequest
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import get_random_string
from django.utils.translation import gettext_lazy as _

from bitfield import TypedClassBitField
from sentry.auth.authenticators import available_authenticators
from sentry.backup.dependencies import (
    ImportKind,
    NormalizedModelName,
    PrimaryKeyMap,
    get_model_name,
)
from sentry.backup.helpers import ImportFlags
from sentry.backup.sanitize import SanitizableField, Sanitizer
from sentry.backup.scopes import ImportScope, RelocationScope
from sentry.db.models import Model, control_silo_model, sane_repr
from sentry.db.models.indexes import IndexWithPostgresNameLimits
from sentry.db.models.manager.base import BaseManager
from sentry.db.models.manager.base_query_set import BaseQuerySet
from sentry.hybridcloud.models.outbox import ControlOutboxBase, outbox_context
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.models.organizationmapping import OrganizationMapping
from sentry.models.organizationmembermapping import OrganizationMemberMapping
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.organizations.services.organization import RpcCellUser, organization_service
from sentry.service_accounts.models import ServiceAccount
from sentry.types.cell import find_all_cell_names, find_cells_for_user
from sentry.users.models.authenticator import Authenticator
from sentry.users.models.lostpasswordhash import LostPasswordHash
from sentry.users.models.user_avatar import UserAvatar
from sentry.users.models.useremail import UserEmail
from sentry.users.services.user import RpcUser
from sentry.utils.http import absolute_uri

audit_logger = logging.getLogger("sentry.audit.user")
logger = logging.getLogger(__name__)

MAX_USERNAME_LENGTH = 128
MAX_EMAIL_LENGTH = 200
RANDOM_PASSWORD_ALPHABET = ascii_letters + digits
RANDOM_PASSWORD_LENGTH = 32


def _writes_staff_access(written_fields: Iterable[str] | None) -> bool:
    # None means a full save, which writes every field
    if written_fields is None:
        return True
    return "is_staff" in written_fields


class EmailTakenError(IntegrityError):
    """
    Raised by User.save() when the user's primary email is held by another user.
    It is an IntegrityError so callers that already catch that keep working.
    """


_EMAIL_UNIQUE_CONSTRAINT = "auth_user_email_unique_key"
_USERNAME_CONSTRAINT = "auth_user_username_key"


class UserQuerySet(BaseQuerySet["User"]):
    def update(self, **kwargs: Any) -> int:
        # save() checks that no other user holds the new email and keeps email_unique in step.
        if "email" in kwargs:
            raise ValueError("Use save() to change User.email")
        return super().update(**kwargs)


class UserManager(BaseManager["User"], DjangoUserManager["User"]):
    _queryset_class = UserQuerySet


@control_silo_model
class User(Model, AbstractBaseUser):
    __relocation_scope__ = RelocationScope.User
    __relocation_custom_ordinal__ = ["username"]

    backend: str  # abstract -- from `django.contrib.auth`

    # outbox settings
    replication_version: int = 2

    username = models.CharField(_("username"), max_length=MAX_USERNAME_LENGTH, unique=True)
    # this column is called first_name for legacy reasons, but it is the entire
    # display name
    name = models.CharField(_("name"), max_length=200, blank=True, db_column="first_name")
    email = models.EmailField(_("email address"), blank=True, max_length=200)
    # temporary field that prevents creating new users with the same email address as an existing user on the DB level
    email_unique = models.EmailField(
        _("unique email address"), null=True, max_length=200, unique=True
    )
    is_staff = models.BooleanField(
        _("staff status"),
        default=False,
        help_text=_("Designates whether the user can log into this admin site."),
    )
    is_active = models.BooleanField(
        _("active"),
        default=True,
        help_text=_(
            "Designates whether this user should be treated as "
            "active. Unselect this instead of deleting accounts."
        ),
    )
    is_unclaimed = models.BooleanField(
        _("unclaimed"),
        default=False,
        db_default=False,
        help_text=_(
            "Designates that this user was imported via the relocation tool, but has not yet been "
            "claimed by the owner of the associated email. Users in this state have randomized "
            "passwords - when email owners claim the account, they are prompted to reset their "
            "password and do a one-time update to their username."
        ),
    )
    is_superuser = models.BooleanField(
        _("superuser status"),
        default=False,
        help_text=_(
            "Designates that this user has all permissions without explicitly assigning them."
        ),
    )
    is_managed = models.BooleanField(
        _("managed"),
        default=False,
        help_text=_(
            "Designates whether this user should be treated as "
            "managed. Select this to disallow the user from "
            "modifying their account (username, password, etc)."
        ),
    )
    is_sentry_app = models.BooleanField(
        _("is sentry app"),
        null=True,
        default=None,
        help_text=_(
            "Designates whether this user is the entity used for Permissions"
            "on behalf of a Sentry App. Cannot login or use Sentry like a"
            "normal User would."
        ),
    )
    is_password_expired = models.BooleanField(
        _("password expired"),
        default=False,
        help_text=_("If set to true then the user needs to change the password on next sign in."),
    )
    is_suspended = models.BooleanField(
        _("suspended"),
        default=False,
        db_default=False,
        help_text=_(
            "Designates whether this user account has been suspended by an admin. "
            "Suspended users cannot log in but their account and data are preserved."
        ),
    )
    last_password_change = models.DateTimeField(
        _("date of last password change"),
        null=True,
        help_text=_("The date the password was changed last."),
    )

    class flags(TypedClassBitField):
        # WARNING: Only add flags to the bottom of this list
        # bitfield flags are dependent on their order and inserting/removing
        # flags from the middle of the list will cause bits to shift corrupting
        # existing data.

        # Do we need to ask this user for newsletter consent?
        newsletter_consent_prompt: bool

        bitfield_default = 0

    session_nonce = models.CharField(max_length=12, null=True)

    date_joined = models.DateTimeField(_("date joined"), default=timezone.now)
    last_active = models.DateTimeField(_("last active"), default=timezone.now, null=True)

    avatar_type = models.PositiveSmallIntegerField(
        default=0, db_default=0, choices=UserAvatar.AVATAR_TYPES
    )
    avatar_url = models.CharField(
        _("avatar url"), default=None, db_default=None, max_length=120, null=True
    )

    objects: ClassVar[UserManager] = UserManager(cache_fields=["pk"])

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS = ["email"]

    class Meta:
        app_label = "sentry"
        db_table = "auth_user"
        indexes = (
            IndexWithPostgresNameLimits(Upper("username"), name="auth_user_username_upper_idx"),
            IndexWithPostgresNameLimits(Upper("email"), name="auth_user_email_upper_idx"),
            IndexWithPostgresNameLimits(
                Upper("email_unique"), name="auth_user_email_unique_upper_idx"
            ),
        )
        verbose_name = _("user")
        verbose_name_plural = _("users")

    __repr__ = sane_repr("id")

    def class_name(self) -> str:
        return "User"

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        if self.username == "sentry":
            raise Exception('You cannot delete the "sentry" user as it is required by Sentry.')
        with outbox_context(
            transaction.atomic(using=router.db_for_write(User)),
            flush=False,
        ):
            avatar = self.avatar.first()
            if avatar:
                avatar.delete()
            for outbox in self.outboxes_for_update(is_user_delete=True):
                outbox.save()
            return super().delete(*args, **kwargs)

    def update(self, *args: Any, **kwds: Any) -> int:
        with outbox_context(
            transaction.atomic(using=router.db_for_write(User)),
            flush=False,
        ):
            if _writes_staff_access(kwds.keys()):
                was_staff = User.read_staff_access(self.pk)
            else:
                was_staff = self.is_staff
            result = super().update(*args, **kwds)
            for outbox in self.outboxes_for_update(was_staff=was_staff):
                outbox.save()
            return result

    def save(self, *args: Any, **kwargs: Any) -> None:
        is_test_user = kwargs.pop("is_test_user", False)
        is_relocated_user = kwargs.pop("is_relocated_user", False)
        try:
            with outbox_context(transaction.atomic(using=router.db_for_write(User)), flush=False):
                if not self.username:
                    self.username = self.email
                update_fields = kwargs.get("update_fields")
                # hot paths like login do a partial save, let these through without checking email fields
                writes_email = update_fields is None or "email" in update_fields
                # for testing purposes, we want to be able to create new users with existing emails
                if not is_test_user and writes_email:
                    if self.pk is None and is_relocated_user:
                        # Left empty so the import can't fail on an address another user holds.
                        # The user's next save() fills it if no one else has the address.
                        self.email_unique = None
                    elif self.pk is None:
                        if not self.email:
                            raise ValueError("Cannot create a user without an email")
                        if User.is_email_taken(self.email):
                            raise EmailTakenError(
                                "Cannot create a user with an email another user holds"
                            )
                        self.email_unique = self.email
                    else:
                        current_email = User.objects.values_list("email", flat=True).get_or_none(
                            id=self.pk
                        )
                        is_changing_email = (
                            current_email is not None and current_email != self.email
                        )
                        email_taken = User.is_email_taken(self.email, exclude_user_id=self.pk)
                        if is_changing_email and email_taken:
                            raise EmailTakenError(
                                "Cannot change primary email to an address another user holds"
                            )
                        # Unchanged email that's shared with another user: leave email_unique empty.
                        self.email_unique = None if email_taken else self.email
                    # a partial save that writes email must also write email_unique
                    if update_fields is not None:
                        kwargs["update_fields"] = {*update_fields, "email_unique"}

                if self.pk is not None and _writes_staff_access(update_fields):
                    was_staff = User.read_staff_access(self.pk)
                else:
                    was_staff = self.is_staff
                result = super().save(*args, **kwargs)
                for outbox in self.outboxes_for_update(was_staff=was_staff):
                    outbox.save()
                return result
        except IntegrityError as e:
            from sentry.auth.email_verification import hash_email  # circular import

            constraint = getattr(getattr(e.__cause__, "diag", None), "constraint_name", None)
            logger.info(
                "IntegrityError when attempting to save a user",
                extra={
                    "user_id": self.pk,
                    "email_hash": hash_email(self.email) if self.email else None,
                    "is_relocated_user": is_relocated_user,
                    "constraint": constraint,
                },
            )

            # raise EmailTakenError when the clash is on email_unique, or on username when username is email
            if constraint == _EMAIL_UNIQUE_CONSTRAINT or (
                constraint == _USERNAME_CONSTRAINT and self.username == self.email
            ):
                raise EmailTakenError(str(e)) from e
            raise

    def has_2fa(self) -> bool:
        return Authenticator.objects.filter(
            user_id=self.id, type__in=[a.type for a in available_authenticators(ignore_backup=True)]
        ).exists()

    def get_unverified_emails(self) -> BaseQuerySet[UserEmail]:
        return self.emails.filter(is_verified=False)

    def get_verified_emails(self) -> BaseQuerySet[UserEmail]:
        return self.emails.filter(is_verified=True)

    def has_verified_emails(self) -> bool:
        return self.get_verified_emails().exists()

    def has_unverified_emails(self) -> bool:
        return self.get_unverified_emails().exists()

    def has_verified_primary_email(self) -> bool:
        return self.emails.filter(is_verified=True, email=self.email).exists()

    def has_usable_password(self) -> bool:
        if self.password == "" or self.password is None:
            # This is the behavior we've been relying on from Django 1.6 - 2.0.
            # In 2.1, a "" or None password is considered usable.
            # Removing this override requires identifying all the places
            # to put set_unusable_password and a migration.
            return False
        return super().has_usable_password()

    def get_label(self) -> str:
        return self.email or self.username or str(self.id)

    def get_display_name(self) -> str:
        return self.name or self.email or self.username

    def get_full_name(self) -> str:
        return self.name

    def get_salutation_name(self) -> str:
        name = self.name or self.username.split("@", 1)[0].split(".", 1)[0]
        first_name = name.split(" ", 1)[0]
        return first_name.capitalize()

    def get_avatar_type(self) -> str:
        return self.get_avatar_type_display()

    def get_actor_identifier(self) -> str:
        return f"user:{self.id}"

    def send_signed_url_confirm_email_singular(
        self, email: str, signed_data: str, is_new_user: bool = False
    ) -> None:
        from sentry.utils.email import MessageBuilder

        context = {
            "user": self,
            "url": absolute_uri(reverse("sentry-account-confirm-signed-email", args=[signed_data])),
            "confirm_email": email,
            "is_new_user": is_new_user,
        }

        msg = MessageBuilder(
            subject=f"{settings.EMAIL_SUBJECT_PREFIX}Confirm Email",
            template="sentry/emails/confirm_email.txt",
            html_template="sentry/emails/confirm_email.html",
            type="user.confirm_email",
            context=context,
        )
        msg.send_async([email])

    def send_confirm_email_singular(self, email: UserEmail, is_new_user: bool = False) -> None:
        from sentry.utils.email import MessageBuilder

        if not email.hash_is_valid():
            email.set_hash()
            email.save()

        context = {
            "user": self,
            "url": absolute_uri(
                reverse("sentry-account-confirm-email", args=[self.id, email.validation_hash])
            ),
            "confirm_email": email.email,
            "is_new_user": is_new_user,
        }
        msg = MessageBuilder(
            subject=f"{settings.EMAIL_SUBJECT_PREFIX}Confirm Email",
            template="sentry/emails/confirm_email.txt",
            html_template="sentry/emails/confirm_email.html",
            type="user.confirm_email",
            context=context,
        )
        msg.send_async([email.email])

    def send_confirm_emails(self, is_new_user: bool = False) -> None:
        email_list = self.get_unverified_emails()
        for email in email_list:
            self.send_confirm_email_singular(email, is_new_user)

    @staticmethod
    def read_staff_access(user_id: int) -> bool:
        stored_row = User.objects.filter(pk=user_id).values_list("is_staff", flat=True)
        stored_is_staff = stored_row.first()
        if stored_is_staff is None:
            return False
        return stored_is_staff

    def outboxes_for_update(
        self, is_user_delete: bool = False, was_staff: bool = False
    ) -> list[ControlOutboxBase]:
        involves_staff = was_staff or self.is_staff
        return User.outboxes_for_user_update(
            self.id,
            is_user_delete=is_user_delete,
            involves_staff=involves_staff,
            is_active=self.is_active,
        )

    @staticmethod
    def outboxes_for_user_update(
        identifier: int,
        is_user_delete: bool = False,
        involves_staff: bool = False,
        is_active: bool = True,
    ) -> list[ControlOutboxBase]:
        # User deletions must fan out to all cells to ensure cascade behavior
        # of anything with a HybridCloudForeignKey, even if the user is no longer
        # a member of any organizations in that cell.
        if is_user_delete:
            user_cells = set(find_all_cell_names())
        # Staff can open _admin in any cell, so any cell may cache them, including
        # a user whose staff access this change removes. A deactivated user may still
        # be cached as active in a cell they have left.
        elif involves_staff or not is_active:
            user_cells = set(find_all_cell_names())
        else:
            user_cells = find_cells_for_user(identifier)

        return OutboxCategory.USER_UPDATE.as_control_outboxes(
            cell_names=user_cells,
            object_identifier=identifier,
            shard_identifier=identifier,
        )

    def merge_to(from_user: User, to_user: User) -> None:
        # TODO: we could discover relations automatically and make this useful
        from sentry.models.auditlogentry import AuditLogEntry
        from sentry.models.authidentity import AuthIdentity
        from sentry.models.organizationmembermapping import OrganizationMemberMapping
        from sentry.users.models.authenticator import Authenticator
        from sentry.users.models.identity import Identity
        from sentry.users.models.user_avatar import UserAvatar
        from sentry.users.models.user_option import UserOption
        from sentry.users.models.useremail import UserEmail

        from_user_id = from_user.id
        to_user_id = to_user.id

        audit_logger.info(
            "user.merge", extra={"from_user_id": from_user_id, "to_user_id": to_user_id}
        )

        organization_ids = OrganizationMemberMapping.objects.filter(
            user_id=from_user_id
        ).values_list("organization_id", flat=True)

        for organization_id in organization_ids:
            organization_service.merge_users(
                organization_id=organization_id, from_user_id=from_user_id, to_user_id=to_user_id
            )

            # Update all organization control models that don't use user_id
            with outbox_context(
                transaction.atomic(using=router.db_for_write(OrganizationMemberMapping)),
                flush=False,
            ):
                # Update records individually as OrgAuthToken and ServiceAccount have outboxes
                for token in OrgAuthToken.objects.filter(
                    organization_id=organization_id, created_by_id=from_user_id
                ):
                    token.created_by_id = to_user_id
                    token.save()
                for service_account in ServiceAccount.objects.filter(
                    organization_id=organization_id, created_by_id=from_user_id
                ):
                    service_account.created_by_id = to_user_id
                    service_account.save()

        # Update any member map records where the the merged user was the inviter
        queryset = OrganizationMemberMapping.objects.filter(inviter_id=from_user_id)
        queryset.update(inviter_id=to_user_id)

        # While it would be nice to make the following changes in a transaction, there are too many
        # unique constraints to make this feasible. Instead, we just do it sequentially and ignore
        # the `IntegrityError`s.
        user_related_models = (
            Authenticator,
            Identity,
            UserAvatar,
            UserEmail,
            UserOption,
            OrganizationMemberMapping,
        )
        with outbox_context(flush=False):
            for model in user_related_models:
                for obj in model.objects.filter(user_id=from_user_id):
                    try:
                        with transaction.atomic(using=router.db_for_write(User)):
                            obj.update(user_id=to_user_id)
                    except IntegrityError:
                        pass

        # users can be either the subject or the object of actions which get logged
        AuditLogEntry.objects.filter(actor=from_user).update(actor=to_user)
        AuditLogEntry.objects.filter(target_user=from_user).update(target_user=to_user)

        with outbox_context(flush=False):
            # remove any SSO identities that exist on from_user that might conflict
            # with to_user's existing identities (only applies if both users have
            # SSO identities in the same org), then pass the rest on to to_user
            # NOTE: This could, become calls to identity_service.delete_ide
            for ai in AuthIdentity.objects.filter(
                user=from_user,
                auth_provider__organization_id__in=AuthIdentity.objects.filter(
                    user_id=to_user_id
                ).values("auth_provider__organization_id"),
            ):
                ai.delete()
            for ai in AuthIdentity.objects.filter(user_id=from_user.id):
                ai.update(user=to_user)

    def set_password(self, raw_password: str | None) -> None:
        super().set_password(raw_password)
        self.last_password_change = timezone.now()
        self.is_password_expired = False

    def refresh_session_nonce(self, request: HttpRequest | None = None) -> None:
        self.session_nonce = get_random_string(12)
        if request is not None:
            request.session["_nonce"] = self.session_nonce

    def has_org_requiring_2fa(self) -> bool:
        from sentry.models.organization import OrganizationStatus

        return OrganizationMemberMapping.objects.filter(
            user_id=self.id,
            organization_id__in=Subquery(
                OrganizationMapping.objects.filter(
                    require_2fa=True,
                    status=OrganizationStatus.ACTIVE,
                ).values("organization_id")
            ),
        ).exists()

    def clear_lost_passwords(self) -> None:
        LostPasswordHash.objects.filter(user=self).delete()

    def normalize_before_relocation_import(
        self, pk_map: PrimaryKeyMap, scope: ImportScope, flags: ImportFlags
    ) -> int | None:
        old_pk = super().normalize_before_relocation_import(pk_map, scope, flags)
        if old_pk is None:
            return None

        # Importing in any scope besides `Global` (which does a naive, blanket restore of all data)
        # and `Config` (which is explicitly meant to import admin accounts) should strip all
        # incoming users of their admin privileges.
        if scope not in {ImportScope.Config, ImportScope.Global}:
            self.is_staff = False
            self.is_superuser = False
            self.is_managed = False

        # No need to mark users newly "unclaimed" when doing a global backup/restore.
        if scope != ImportScope.Global or self.is_unclaimed:
            # New users are marked unclaimed.
            self.is_unclaimed = True

            # Give the user a cryptographically secure random password. The purpose here is to have
            # a password that NO ONE knows - the only way to log into this account is to use the
            # "claim your account" flow to create a new password (or to click "lost password" and
            # end up there anyway), at which point we'll detect the user's `is_unclaimed` status and
            # prompt them to change their `username` as well.
            self.set_password(
                "".join(
                    secrets.choice(RANDOM_PASSWORD_ALPHABET) for _ in range(RANDOM_PASSWORD_LENGTH)
                )
            )

        return old_pk

    @classmethod
    def is_username_available(cls, username: str, *, exclude_user_id: int = 0) -> bool:
        """
        A username is available only if it is not already in use as another account's
        username, primary email, or verified email. Login resolves a username before
        falling back to email (see find_users in sentry/utils/auth.py), so a username
        equal to an email another account owns would collide with its login identity.

        `exclude_user_id` is the user being updated (excluded from the check); leave it
        as the default when checking a not-yet-saved user (e.g. a relocation import).
        """
        if cls.is_email_taken(username, exclude_user_id=exclude_user_id):
            return False

        verified_email_taken = (
            UserEmail.objects.filter(email__iexact=username, is_verified=True)
            .exclude(user_id=exclude_user_id)
            .exists()
        )
        return not verified_email_taken

    @classmethod
    def is_email_taken(cls, email: str, exclude_user_id: int | None = None) -> bool:
        """
        Call this before giving a user a primary email, at signup or when they change
        it. Returns True if another user already has a claim on the address.

        Another user has a claim if the address is their primary email, their
        email_unique, or their username. Username counts because login resolves a username
        before falling back to email (see find_users in sentry/utils/auth.py), so a username
        equal to an email another account owns would collide with its login identity.

        Pass exclude_user_id when changing an existing user's email, so their own row
        is not counted against them. Leave it out for a new user.

        The comparison ignores case and leans towards answering "taken": the database
        upper-cases both sides, and a few non-English characters upper-case to a plain
        English letter, so an address that differs from an existing one only by such a
        character is refused.
        Do not use this to decide that two addresses belong to the same person;
        use emails_match in sentry.auth.email.
        """
        existing_users = cls.objects.all()
        if exclude_user_id is not None:
            existing_users = existing_users.exclude(id=exclude_user_id)

        # One query per column: OR-ing them pushes the planner into a SeqScan.
        # Stops at the first match.
        return (
            existing_users.filter(email__iexact=email).exists()
            or existing_users.filter(email_unique__iexact=email).exists()
            or existing_users.filter(username__iexact=email).exists()
        )

    def write_relocation_import(
        self, scope: ImportScope, flags: ImportFlags
    ) -> tuple[int, ImportKind] | None:
        # Internal function that factors out some common logic.
        def do_write() -> tuple[int, ImportKind]:
            from sentry.users.api.endpoints.user_details import (
                BaseUserSerializer,
                SuperuserUserSerializer,
                UserSerializer,
            )
            from sentry.users.services.lost_password_hash.impl import (
                DatabaseLostPasswordHashService,
            )

            serializer_cls: type[BaseUserSerializer]
            if scope not in {ImportScope.Config, ImportScope.Global}:
                serializer_cls = UserSerializer
            else:
                serializer_cls = SuperuserUserSerializer

            serializer_user = serializer_cls(instance=self, data=model_to_dict(self), partial=True)
            serializer_user.is_valid(raise_exception=True)

            self.save(force_insert=True, is_relocated_user=True)

            if scope != ImportScope.Global:
                DatabaseLostPasswordHashService().get_or_create(user_id=self.id)

            # TODO(getsentry/team-ospo#191): we need to send an email informing the user of their
            # new account with a resettable password - we'll need to figure out where in the process
            # that actually goes, and how to prevent it from happening during the validation pass.
            return (self.pk, ImportKind.Inserted)

        # Merging is enabled only for SAAS_TO_SAAS relocations, where the data is
        # server-generated and `username` is unique, so matching on username alone is safe.
        # Reuse the existing account instead of inserting.
        if flags.merge_users:
            username_match = User.objects.filter(username__iexact=self.username).first()  # noqa: S035
            if username_match:
                return (username_match.pk, ImportKind.Existing)

        # Suffix until the username collides with neither an existing username nor email.
        # The standard slug helper (unique_db_instance) does not support cross-column checking.
        if not User.is_username_available(self.username):
            base = self.username[: MAX_USERNAME_LENGTH - 13]
            for _ in range(3):
                # 3 chances to create a random suffix - randomly selecting an exact duplicate should be almost impossible
                suffix = get_random_string(12, allowed_chars="abcdefghijklmnopqrstuvwxyz0123456789")
                self.username = f"{base}-{suffix}"
                if User.is_username_available(self.username):
                    return do_write()
            raise RuntimeError("Could not generate a unique username during relocation import")

        return do_write()

    @classmethod
    def sanitize_relocation_json(
        cls, json: Any, sanitizer: Sanitizer, model_name: NormalizedModelName | None = None
    ) -> None:
        model_name = get_model_name(cls) if model_name is None else model_name
        super().sanitize_relocation_json(json, sanitizer, model_name)

        sanitizer.set_string(json, SanitizableField(model_name, "username"))
        sanitizer.set_string(json, SanitizableField(model_name, "session_nonce"))

    @classmethod
    def handle_async_deletion(
        cls,
        identifier: int,
        cell_name: str,
        shard_identifier: int,
        payload: Mapping[str, Any] | None,
    ) -> None:
        from sentry.hybridcloud.rpc.caching import cell_caching_service
        from sentry.users.services.user.service import get_many_by_id, get_user

        cell_caching_service.clear_key(key=get_user.key_from(identifier), cell_name=cell_name)
        cell_caching_service.clear_key(key=get_many_by_id.key_from(identifier), cell_name=cell_name)

    def handle_async_replication(self, cell_name: str, shard_identifier: int) -> None:
        from sentry.hybridcloud.rpc.caching import cell_caching_service
        from sentry.users.services.user.service import get_many_by_id, get_user

        cell_caching_service.clear_key(key=get_user.key_from(self.id), cell_name=cell_name)
        cell_caching_service.clear_key(key=get_many_by_id.key_from(self.id), cell_name=cell_name)
        organization_service.update_cell_user(
            user=RpcCellUser(
                id=self.id,
                is_active=self.is_active,
                email=self.email,
            ),
            cell_name=cell_name,
        )


# HACK(dcramer): last_login needs nullable for Django 1.8
User._meta.get_field("last_login").null = True


# When a user logs out, we want to always log them out of all
# sessions and refresh their nonce.
@receiver(user_logged_out, sender=User)
def refresh_user_nonce(
    sender: User | RpcUser | None, request: HttpRequest | None, user: User | None, **kwargs: Any
) -> None:
    if user is None:
        return
    user.refresh_session_nonce()
    user.save(update_fields=["session_nonce"])


@receiver(user_logged_out, sender=RpcUser)
def refresh_api_user_nonce(
    sender: RpcUser | None, request: HttpRequest | None, user: User | None, **kwargs: Any
) -> None:
    if user is None:
        return
    user = User.objects.get(id=user.id)
    refresh_user_nonce(sender, request, user, **kwargs)


OutboxCategory.USER_UPDATE.connect_control_model_updates(User)
