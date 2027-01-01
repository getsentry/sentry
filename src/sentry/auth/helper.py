from __future__ import annotations

import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import meteorjson as orjson
import sentry_sdk
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.models import AnonymousUser
from django.db import IntegrityError, router, transaction
from django.db.models import F
from django.http import HttpResponseRedirect
from django.http.request import HttpRequest
from django.http.response import HttpResponse, HttpResponseBase
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _

from sentry import audit_log, features, options
from sentry.api.invite_helper import ApiInviteHelper, remove_invite_details_from_session
from sentry.audit_log.services.log import AuditLogEvent, log_service
from sentry.auth.email import (
    AmbiguousUserFromEmail,
    emails_match,
    filter_matching_emails,
    resolve_email_to_user,
)
from sentry.auth.email_verification import (
    hash_email,
    is_email_verified_by_trusted_provider,
    is_verification_send_rate_limited,
    send_signup_verification_email,
)
from sentry.auth.exceptions import (
    AuthIdentityUserMismatch,
    IdentityNotValid,
    PipelineStateExpired,
    ProviderMismatch,
)
from sentry.auth.idpmigration import (
    SSO_VERIFICATION_KEY,
    delete_verification_key,
    get_verification_value_from_key,
    send_one_time_account_confirm_link,
)
from sentry.auth.partnership_configs import ChannelName
from sentry.auth.provider import MigratingIdentityId, Provider
from sentry.auth.providers.fly.provider import FlyOAuth2Provider
from sentry.auth.sign_in_verification import is_verification_required
from sentry.auth.store import FLOW_LOGIN, FLOW_SETUP_PROVIDER, AuthHelperSessionStore
from sentry.auth.superuser import is_active_superuser
from sentry.auth.view import AuthView
from sentry.demo_mode.utils import is_demo_mode_enabled, is_demo_org, is_demo_user
from sentry.hybridcloud.models.outbox import OutboxDatabaseError, OutboxFlushError, outbox_context
from sentry.locks import locks
from sentry.models.authidentity import AuthIdentity
from sentry.models.authprovider import AuthProvider
from sentry.models.organization import Organization
from sentry.organizations.absolute_url import generate_organization_url
from sentry.organizations.services.organization import (
    RpcOrganization,
    RpcOrganizationFlagsUpdate,
    RpcOrganizationMember,
    RpcOrganizationMemberFlags,
    organization_service,
)
from sentry.pipeline.base import Pipeline
from sentry.pipeline.constants import PIPELINE_STATE_TTL
from sentry.pipeline.store import PipelineSessionStore
from sentry.signals import sso_enabled, user_signup
from sentry.tasks.auth.auth import email_missing_links_control
from sentry.users.models.user import User
from sentry.users.models.useremail import UserEmail
from sentry.users.services.user.service import user_service
from sentry.utils import auth, metrics
from sentry.utils.audit import create_audit_entry
from sentry.utils.cache import cache
from sentry.utils.glob import glob_star_match
from sentry.utils.hashlib import md5_text
from sentry.utils.http import absolute_uri
from sentry.utils.retries import TimedRetryPolicy
from sentry.utils.urls import add_params_to_url
from sentry.web.forms.accounts import AuthenticationForm
from sentry.web.frontend.signup_email_verification import (
    PENDING_EXPIRY_TEXT_SESSION_KEY,
    PENDING_VERIFICATION_SESSION_KEY,
    _get_signup_url,
)
from sentry.web.helpers import render_to_response

from . import manager

if TYPE_CHECKING:
    from django.utils.functional import _StrPromise  # fake type added by django-stubs

logger = logging.getLogger("sentry.auth")

OK_LINK_IDENTITY = _("You have successfully linked your account to your SSO provider.")

OK_SETUP_SSO = _(
    "SSO has been configured for your organization and any existing members have been sent an email to link their accounts."
)

ERR_UID_MISMATCH = _("There was an error encountered during authentication.")

ERR_NOT_AUTHED = _("You must be authenticated to link accounts.")

ERR_INVALID_IDENTITY = _("The provider did not return a valid user identity.")

ERR_IDENTITY_CONFLICT = _(
    "An account already exists for this email address."
    " Try logging in with your existing credentials instead."
)

ERR_NEW_USER_SETUP_FAILED = _("Something went wrong finishing your signup. Please try again.")

ERR_USER_SUSPENDED = _("Your account has been suspended.")

ERR_MERGE_FAILED = _(
    "Unable to merge accounts. Please verify your email address to link your SSO identity."
)

# The login page of an install with one organization can offer only SSO, so it needs the reset.
ERR_LOGIN_BEFORE_LINKING = _(
    # The line break keeps the text clear of the alert's close button.
    "This browser is new to your account.\n"
    '<a href="{login_url}">Log in with your password</a> or '
    '<a href="{recover_url}">reset your password</a>, then sign in with SSO again.'
)


class NewUserTransactionFailed(Exception):
    pass


def _sso_verification_required(email: str) -> bool:
    """Check if email verification at signup is required for this email"""
    force_emails = options.get("auth.email-verification-at-signup.force-in-experiment") or []
    in_allowlist = any(glob_star_match(p, email) for p in force_emails)

    return options.get("auth.email-verification-at-signup.sso-enabled") or in_allowlist


@dataclass
class AuthIdentityHandler:
    # SSO auth handler

    auth_provider: AuthProvider
    provider: Provider
    organization: RpcOrganization
    request: HttpRequest
    identity: Mapping[str, Any]
    referrer: str | None = "in-app"

    @cached_property
    def user(self) -> User | AnonymousUser:
        # Session identity is authoritative for authenticated users.
        # Fetch from DB to unwrap SimpleLazyObject<RpcUser> into a real User
        # instance that auth.login() and model operations require.
        if self.request.user.is_authenticated:
            return User.objects.get(id=self.request.user.id)
        # For unauthenticated flows (e.g. is_account_verified), resolve by IdP email.
        email = self.identity.get("email")
        if email:
            try:
                return (
                    resolve_email_to_user(email, organization=self.organization)
                    or self.request.user
                )
            except AmbiguousUserFromEmail as e:
                self.warn_about_ambiguous_email(email, e.users, e.users[0])
                return e.users[0]
        return self.request.user  # AnonymousUser

    @staticmethod
    def warn_about_ambiguous_email(email: str, users: Collection[User], chosen_user: User) -> None:
        with sentry_sdk.isolation_scope() as scope:
            scope.set_level("warning")
            scope.set_tag("email", email)
            scope.set_extra("user_ids", [user.id for user in users])
            scope.set_extra("chosen_user", chosen_user.id)
            sentry_sdk.capture_message("Handling identity from ambiguous email address")

    class _NotCompletedSecurityChecks(Exception):
        pass

    def _login(self, user: Any, *, complete_sso: bool = True) -> None:
        metrics.incr(
            "sso.login_attempt",
            tags={
                "provider": self.provider.key,
            },
            sample_rate=1.0,
            skip_internal=False,
        )

        after_2fa_url = self.request.build_absolute_uri(reverse("sentry-auth-sso"))

        # Passing organization_id marks the organization's SSO session complete.
        # When the member is only authenticating to reach the confirmation page
        # (complete_sso=False), do not mark SSO complete yet: completing it before
        # they confirm would grant org access while the asserted identity is still
        # unlinked. The later op=confirm completes SSO.
        user_was_logged_in = auth.login(
            self.request,
            user,
            after_2fa=after_2fa_url,
            organization_id=self.organization.id if complete_sso else None,
        )
        if not user_was_logged_in:
            raise self._NotCompletedSecurityChecks()

        metrics.incr(
            "sso.login_success",
            tags={
                "provider": self.provider.key,
            },
            sample_rate=1.0,
            skip_internal=False,
        )

    @staticmethod
    def _set_linked_flag(member: RpcOrganizationMember) -> None:
        if member.flags.sso__invalid or not member.flags.sso__linked:
            member.flags.sso__invalid = False
            member.flags.sso__linked = True

            organization_service.update_membership_flags(organization_member=member)

    def handle_existing_identity(
        self,
        state: PipelineSessionStore,
        auth_identity: AuthIdentity,
    ) -> HttpResponseRedirect:
        # TODO(dcramer): this is very similar to attach
        now = timezone.now()
        auth_identity.update(
            data=self.provider.update_identity(
                new_data=self.identity.get("data", {}), current_data=auth_identity.data
            ),
            last_verified=now,
            last_synced=now,
        )

        member = organization_service.check_membership_by_id(
            organization_id=self.organization.id, user_id=auth_identity.user.id
        )
        if member is None:
            # this is likely the case when someone was removed from the org
            # but still has access to rejoin
            member = self._handle_new_membership(auth_identity)
        else:
            self._set_linked_flag(member)

        user = auth_identity.user
        user.backend = settings.AUTHENTICATION_BACKENDS[0]

        data = state.data
        subdomain = None
        if data:
            subdomain = data.get("subdomain") or None
        if features.has("system:multi-region"):
            subdomain = self.organization.slug

        try:
            self._login(user)
        except self._NotCompletedSecurityChecks:
            return HttpResponseRedirect(
                self._get_login_redirect(subdomain, default_to_organization=False)
            )

        state.clear()

        if not is_active_superuser(self.request):
            # set activeorg to ensure correct redirect upon logging in
            auth.set_active_org(self.request, self.organization.slug)
        return HttpResponseRedirect(self._get_login_redirect(subdomain))

    def _get_login_redirect(
        self, subdomain: str | None, *, default_to_organization: bool = True
    ) -> str:
        # TODO(domains) Passing this method the organization should let us consolidate and simplify subdomain
        # state tracking.
        if default_to_organization:
            default_redirect_url = (
                reverse("issues")
                if subdomain is not None
                else Organization.get_url(self.organization.slug)
            )
            login_redirect_url = auth.get_login_redirect(self.request, default=default_redirect_url)
        else:
            login_redirect_url = auth.get_login_redirect(self.request)
        if subdomain is not None:
            url_prefix = generate_organization_url(subdomain)
            login_redirect_url = absolute_uri(login_redirect_url, url_prefix=url_prefix)
        return login_redirect_url

    def _handle_membership(
        self,
        request: HttpRequest,
        organization: RpcOrganization,
        auth_identity: AuthIdentity,
    ) -> tuple[User, RpcOrganizationMember]:
        user = User.objects.get(id=auth_identity.user_id)

        if is_demo_user(user) and not is_demo_org(organization):
            sentry_sdk.capture_message(
                "Demo user cannot be added to an organization that is not a demo organization.",
                level="warning",
                extras={
                    "user_id": user.id,
                    "organization_id": organization.id,
                },
            )
            raise Exception(
                "Demo user cannot be added to an organization that is not a demo organization."
            )

        # If the user is either currently *pending* invite acceptance (as indicated
        # from the invite token and member id in the session) OR an existing invite exists on this
        # organization for the email provided by the identity provider.
        invite_helper = ApiInviteHelper.from_session_or_email(
            request=request, organization_id=organization.id, email=user.email, logger=logger
        )
        if invite_helper and not self._can_claim_invite(user, invite_helper):
            logger.info(
                "sso.login-pipeline.invite-claim-skipped",
                extra={
                    "organization_id": organization.id,
                    "user_id": user.id,
                    "organization_member_id": invite_helper.invite_context.member.id
                    if invite_helper.invite_context.member
                    else None,
                },
            )
            invite_helper = None

        # If we are able to accept an existing invite for the user for this
        # organization, do so, otherwise handle new membership
        if invite_helper:
            if invite_helper.invite_approved:
                rpc_om = invite_helper.accept_invite(user)
                assert rpc_om
                self._set_linked_flag(rpc_om)
                return user, rpc_om

            # It's possible the user has an _invite request_ that hasn't been approved yet,
            # and is able to join the organization without an invite through the SSO flow.
            # In that case, delete the invite request and create a new membership.
            invite_helper.handle_invite_not_approved()

        flags = RpcOrganizationMemberFlags(sso__linked=True)
        # if the org doesn't have the ability to add members then anyone who got added
        # this way should be disabled until the org upgrades
        if not features.has("organizations:invite-members", organization):
            flags.member_limit__restricted = True

        # Otherwise create a new membership
        om = organization_service.add_organization_member(
            organization_id=organization.id,
            default_org_role=organization.default_role,
            role=organization.default_role,
            user_id=user.id,
            flags=flags,
        )
        return user, om

    def _can_claim_invite(self, user: User, invite_helper: ApiInviteHelper) -> bool:
        """
        Decide whether the pending invite found for this SSO join can be linked to
        ``user``. Requires one of:
        - a valid invite token in the session (the user followed the emailed link),
        - the identity provider asserted the invited address, or
        - the invited address is a verified email on the user's account.
        """
        member = invite_helper.invite_context.member
        if member is None:
            return False

        if member.user_id is not None:
            # Not a pending invite: only the user it already belongs to may use it.
            return member.user_id == user.id

        if invite_helper.valid_token:
            return True

        if not member.email:
            return False

        idp_email = self.identity.get("email")
        if idp_email and emails_match(member.email, idp_email):
            return True

        return bool(
            filter_matching_emails(
                UserEmail.objects.filter(user_id=user.id, is_verified=True), member.email
            )
        )

    def _handle_new_membership(self, auth_identity: AuthIdentity) -> RpcOrganizationMember:
        user, om = self._handle_membership(
            request=self.request,
            organization=self.organization,
            auth_identity=auth_identity,
        )

        log_service.record_audit_log(
            event=AuditLogEvent(
                organization_id=self.organization.id,
                date_added=timezone.now(),
                event_id=audit_log.get_event_id("MEMBER_ADD"),
                actor_user_id=user.id,
                actor_label=user.username,
                ip_address=self.request.META["REMOTE_ADDR"],
                target_object_id=om.id,
                data=om.get_audit_log_metadata(user.email),
                target_user_id=user.id,
            )
        )

        return om

    def _email_verified_via_pending_invite(self) -> bool:
        """
        A valid, approved invite token for this org in the session proves the user clicked a
        link mailed to the invited address, treat that as sufficient proof of email ownership.
        Not literally the same guarantee as completing the signup verification flow:
        the invite token's own trust window (INVITE_DAYS_VALID) can outlive a single pipeline session,
        so a click from days earlier still qualifies.

        Best-effort: this only ever relaxes the verification requirement, so any failure here must fall back to
        requiring verification as usual rather than block account creation.
        """
        try:
            if self.request.user.is_authenticated:
                # An existing (logged in) user that is invited to a new org and declines to link to the existing account
                # ends up here.
                # In a more complicated scenario (ex: user A is a member of org 1, user B is invited to org 1.
                # User A's session is still active and they try to accept user B's invite - edge case but possible),
                # if the existing (logged in) user is already a member of the org that is on the invitation,
                # _get_invite() (used by invite_helper) looks up the invite by request.user_id first, which returns
                # the membership for the logged-in user, not the invite that is in the session.
                # To prevent this mix-up, bail if there is an auth'd user AND that user is already
                # a member of the org on the invitation.
                already_a_member = (
                    organization_service.check_membership_by_id(
                        user_id=self.request.user.id, organization_id=self.organization.id
                    )
                    is not None
                )
                if already_a_member:
                    return False

            invite_helper = ApiInviteHelper.from_session_or_email(
                request=self.request,
                organization_id=self.organization.id,
                email=self.identity["email"],
                logger=logger,
            )
            if (
                invite_helper is None
                or not invite_helper.valid_token
                or not invite_helper.invite_approved
            ):
                return False
            member = invite_helper.invite_context.member
            return member is not None and emails_match(member.email, self.identity["email"])
        except Exception:
            logger.exception("sso.login-pipeline.invite-verification-check-failed")
            return False

    def _get_auth_identity(self, **params: Any) -> AuthIdentity | None:
        try:
            return AuthIdentity.objects.get(auth_provider_id=self.auth_provider.id, **params)
        except AuthIdentity.DoesNotExist:
            return None

    def handle_attach_identity(self, member: RpcOrganizationMember | None = None) -> AuthIdentity:
        """
        Given an already authenticated user, attach or re-attach an identity.
        """
        if self.request.user.is_authenticated and self.request.user.id != self.user.id:
            logger.error(
                "sso.login-pipeline.attach-identity-user-mismatch",
                extra={
                    "organization_id": self.organization.id,
                    "session_user_id": self.request.user.id,
                    "target_user_id": self.user.id,
                    "idp_identity_email": self.identity.get("email"),
                },
            )
            # Defense in depth: shouldn't be possible to reach this point if the user is authenticated.
            # self.user is resolved to request.user earlier in the flow.
            raise AuthIdentityUserMismatch

        auth_identity: AuthIdentity | None = None
        try:
            # This transaction is required to bind the identity to a variable
            # when replication fails. The outbox_context is just to flag
            # that this is an outbox-producing operation.
            with outbox_context(transaction.atomic(router.db_for_write(AuthIdentity))):
                # prioritize identifying by the SSO provider's user ID
                auth_identity = self._get_auth_identity(ident=self.identity["id"])
                if auth_identity is None:
                    # otherwise look for an already attached identity
                    # this can happen if the SSO provider's internal ID changes
                    auth_identity = self._get_auth_identity(user_id=self.user.id)

                if auth_identity is None:
                    assert self.user.is_authenticated
                    auth_is_new = True
                    auth_identity = AuthIdentity.objects.create(
                        auth_provider=self.auth_provider,
                        user_id=self.user.id,
                        ident=self.identity["id"],
                        data=self.identity.get("data", {}),
                    )
                else:
                    auth_is_new = False

                    # TODO(dcramer): this might leave the user with duplicate accounts,
                    # and in that kind of situation its very reasonable that we could
                    # test email addresses + is_managed to determine if we can auto
                    # merge
                    if auth_identity.user_id != self.user.id:
                        wipe = self._wipe_existing_identity(auth_identity)
                    else:
                        wipe = None

                    now = timezone.now()
                    auth_identity.update(
                        user_id=self.user.id,
                        ident=self.identity["id"],
                        data=self.provider.update_identity(
                            new_data=self.identity.get("data", {}),
                            current_data=auth_identity.data,
                        ),
                        last_verified=now,
                        last_synced=now,
                    )

                    logger.info(
                        "sso.login-pipeline.attach-existing-identity",
                        extra={
                            "wipe_result": repr(wipe),
                            "organization_id": self.organization.id,
                            "user_id": self.user.id,
                            "auth_identity_user_id": auth_identity.user.id,
                            "auth_provider_id": self.auth_provider.id,
                            "idp_identity_id": self.identity["id"],
                            "idp_identity_email": self.identity.get("email"),
                        },
                    )
        except (OutboxDatabaseError, OutboxFlushError):
            if auth_identity is None:
                raise

            # Guard against replication fanout failures. The identity has been
            # attached, and its outbox has been committed alongside it,
            # guaranteeing that it will eventually be valid in all regions.
            logger.warning(
                "sso.login-pipeline.attach-identity.outbox-flush-failure",
                extra={
                    "organization_id": self.organization.id,
                    "auth_identity_id": auth_identity.id,
                    "auth_provider_id": self.auth_provider.id,
                },
                exc_info=True,
            )

        if member is None:
            member = self._get_organization_member(auth_identity)
        self._set_linked_flag(member)

        if auth_is_new:
            log_service.record_audit_log(
                event=AuditLogEvent(
                    organization_id=self.organization.id,
                    date_added=timezone.now(),
                    event_id=audit_log.get_event_id("SSO_IDENTITY_LINK"),
                    actor_user_id=self.user.id,
                    actor_label=self.user.username,
                    ip_address=self.request.META["REMOTE_ADDR"],
                    target_object_id=auth_identity.id,
                    target_user_id=self.user.id,
                    data=auth_identity.get_audit_log_data(),
                )
            )

            messages.add_message(self.request, messages.SUCCESS, OK_LINK_IDENTITY)

        return auth_identity

    def _wipe_existing_identity(self, auth_identity: AuthIdentity) -> Any:
        # it's possible the user has an existing identity, let's wipe it out
        # so that the new identifier gets used (other we'll hit a constraint)
        # violation since one might exist for (provider, user) as well as
        # (provider, ident)
        assert self.user.is_authenticated
        with outbox_context(transaction.atomic(router.db_for_write(AuthIdentity)), flush=True):
            deletion_result = (
                AuthIdentity.objects.exclude(id=auth_identity.id)
                .filter(auth_provider=self.auth_provider, user_id=self.user.id)
                .delete()
            )

            for outbox in self.auth_provider.outboxes_for_mark_invalid_sso(auth_identity.user_id):
                outbox.save()

        return deletion_result

    def _get_organization_member(self, auth_identity: AuthIdentity) -> RpcOrganizationMember:
        """
        Check to see if the user has a member associated, if not, create a new membership
        based on the auth_identity email.
        """
        member = organization_service.check_membership_by_id(
            organization_id=self.organization.id, user_id=self.user.id
        )
        if member is None:
            return self._handle_new_membership(auth_identity)
        return member

    def _respond(
        self,
        template: str,
        context: Mapping[str, Any] | None = None,
        status: int = 200,
    ) -> HttpResponse:
        default_context = {"organization": self.organization}
        if context:
            default_context.update(context)

        return render_to_response(template, default_context, self.request, status=status)

    def _post_login_redirect(self, is_new_user: bool | None = None) -> HttpResponseRedirect:
        url = auth.get_login_redirect(self.request)
        if is_new_user is None:
            is_new_user = self.request.POST.get("op") == "newuser"
        if is_new_user:
            # add events that we can handle on the front end
            provider = self.auth_provider.provider if self.auth_provider else None
            params = {
                "frontend_events": orjson.dumps(
                    {"event_name": "Sign Up", "event_label": provider}
                ).decode()
            }
            url = add_params_to_url(url, params)
        response = HttpResponseRedirect(url)

        # Always remove any pending invite cookies, pending invites will have been
        # accepted during the SSO flow.
        remove_invite_details_from_session(self.request)

        return response

    def _matches_sso_confirmation(self, confirmed: Mapping[str, Any]) -> bool:
        """Whether a confirmation deferred through MFA authorizes attaching the
        current assertion: same identity, same user, same organization."""
        return (
            confirmed.get("identity_id") == str(self.identity["id"])
            and confirmed.get("user_id") == (self.user.id if self.user.is_authenticated else None)
            and confirmed.get("organization_id") == self.organization.id
        )

    def _cancel_identity_link(self, state: PipelineSessionStore) -> HttpResponseRedirect:
        """Abort the identity-link pipeline without linking or creating an
        identity, returning a signed-in member to where they would land after
        login. Used when a member declines to link the asserted identity."""
        state.clear()
        return HttpResponseRedirect(auth.get_login_redirect(self.request))

    def has_verified_account(self, verification_value: dict[str, Any]) -> bool:
        """Whether a one-time account-confirmation key authorizes linking this IdP
        identity to ``self.user``: same user, same organization, same IdP identity."""
        if self.user.id is None or verification_value.get("user_id") != self.user.id:
            return False
        if verification_value.get("organization_id") != self.organization.id:
            return False
        if verification_value.get("identity_id") != str(self.identity["id"]):
            return False
        stored_email = verification_value.get("email")
        return isinstance(stored_email, str) and emails_match(stored_email, self.identity["email"])

    @property
    def _logged_in_user(self) -> User | None:
        """The user, if they have authenticated on this session."""
        if is_demo_mode_enabled() and is_demo_user(self.request.user):
            return None

        return self.request.user if self.request.user.is_authenticated else None

    @property
    def _app_user(self) -> User | None:
        """The user, if they are represented persistently in our app."""
        return self.user if isinstance(self.user, User) else None

    def _has_usable_password(self) -> bool:
        return bool(self._app_user and self._app_user.has_usable_password())

    @cached_property
    def _login_form(self) -> AuthenticationForm:
        return AuthenticationForm(
            self.request,
            self.request.POST if self.request.POST.get("op") == "login" else None,
            initial={"username": self._app_user and self._app_user.username},
        )

    def _build_confirmation_response(self, is_new_account: bool) -> HttpResponse:
        existing_user, template = self._dispatch_to_confirmation(is_new_account)

        # A member who is already signed in should not be offered "create a new
        # account" on the link page: declining must cancel, not fork a second
        # account onto the asserted identity.
        allow_new_user = True
        if self._logged_in_user and self._app_user:
            allow_new_user = (
                organization_service.check_membership_by_id(
                    user_id=self._app_user.id, organization_id=self.organization.id
                )
                is None
            )

        context = {
            "identity": self.identity,
            "provider": self.provider_name,
            "identity_display_name": self.identity.get("name") or self.identity.get("email"),
            "identity_identifier": self.identity.get("email") or self.identity.get("id"),
            "existing_user": existing_user,
            "confirmation_url": reverse("sentry-auth-sso"),
            "allow_new_user": allow_new_user,
        }
        if not self._logged_in_user:
            context["login_form"] = self._login_form
        return self._respond(f"sentry/{template}.html", context)

    def _has_verified_signup_email(self, state: PipelineSessionStore) -> bool:
        """Check if the pipeline has a verified email from the verification flow.

        Consumes the marker on read so it can only be used once.
        """
        verified = getattr(state, "verified_email", None)
        if not verified or not isinstance(state, AuthHelperSessionStore):
            return False
        state.verified_email = None
        return verified.lower() == self.identity["email"].lower()

    def _send_sso_verification_email_and_redirect(
        self, email: str, state: PipelineSessionStore
    ) -> HttpResponse:
        """Send the SSO signup verification email (unless already sent for
        this pipeline) and redirect to the pending-verification page.

        If rate limited, match the rate limit response in BaseSignupVerificationView.
        """
        if not getattr(state, "verification_email_sent", False):
            if is_verification_send_rate_limited(email):
                logger.warning(
                    "sso_signup_verification.send_rate_limited",
                    extra={"email_hash": hash_email(email)},
                )
                return self._respond(
                    "sentry/signup-verification-error.html",
                    context={
                        "title": "Too many attempts",
                        "message": "Please wait a moment and try again.",
                        "signup_url": _get_signup_url(),
                    },
                    status=400,
                )
            max_age_minutes = PIPELINE_STATE_TTL // 60
            send_signup_verification_email(
                email=email,
                url_name="sentry-signup-verify-email-sso",
                max_age_minutes=max_age_minutes,
            )
            self.request.session[PENDING_VERIFICATION_SESSION_KEY] = email
            self.request.session[PENDING_EXPIRY_TEXT_SESSION_KEY] = max_age_minutes
            # Setting this refreshes the pipeline's TTL to match the link's max_age,
            # and stops a resubmit from re-sending or re-extending the TTL.
            if isinstance(state, AuthHelperSessionStore):
                state.verification_email_sent = True
        return HttpResponseRedirect(reverse("sentry-signup-verify-email-pending"))

    def handle_unknown_identity(
        self,
        state: PipelineSessionStore,
    ) -> HttpResponse:
        """Handle an SSO login where no AuthIdentity exists yet for this IdP identity.

        Determines whether to link an existing account or create a new one:

        - Authenticated session user who is an org member: auto-link.
        - Unauthenticated user who proved email ownership via verification link: auto-link.
        - Otherwise: show a confirmation page to merge, create, or log in.
        """
        op = self.request.POST.get("op")

        # A member who confirmed the link but was routed through MFA returns here
        # as a plain GET (no op). Honor that confirmation once, so they do not
        # have to confirm again after completing MFA. The marker lives in the
        # pipeline's server-side state, so no op=confirm is ever accepted from a
        # GET (which would bypass the CSRF-protected confirmation form). It is
        # bound to the exact identity/user/org that was confirmed, so a marker
        # left behind by an abandoned MFA can never confirm a different assertion
        # that later lands in the same pipeline.
        if op is None and isinstance(state, AuthHelperSessionStore):
            # Read defensively: the redis-backed descriptor raises AttributeError
            # when the pipeline state exists but this key was never set (the common
            # case), so getattr with a default keeps an unset marker as None.
            confirmed = getattr(state, "sso_confirmed", None)
            if isinstance(confirmed, Mapping) and self._matches_sso_confirmation(confirmed):
                state.sso_confirmed = None
                op = "confirm"

        # we don't trust all IDP email verification, so users can also confirm via one time email link
        is_account_verified = False
        if verification_key := self.request.session.get(SSO_VERIFICATION_KEY):
            verification_value = get_verification_value_from_key(verification_key)
            if verification_value:
                is_account_verified = self.has_verified_account(verification_value)

            logger.info(
                "sso.login-pipeline.verified-email-existing-session-key",
                extra={
                    "user_id": self.user.id,
                    "organization_id": self.organization.id,
                    "has_verification_value": bool(verification_value),
                },
            )

        has_verified_email = self.user.id and cache.get(f"{SSO_VERIFICATION_KEY}:{self.user.id}")
        if has_verified_email and not verification_key:
            logger.info(
                "sso.login-pipeline.verified-email-missing-session-key",
                extra={
                    "user_id": self.user.id,
                    "organization_id": self.organization.id,
                },
            )

        is_new_account = not self.user.is_authenticated  # stateful
        session_owns_target = (
            self.request.user.is_authenticated and self.request.user.id == self.user.id
        )
        # TODO: Unauthenticated users with a trusted IdP email_verified claim
        # now see a confirmation page instead of auto-linking. Consider restoring
        # email_verified trust for known-trustworthy providers (Google, GitHub)
        # or hard-code the other SAML/OAuth IdPs to always have email_verified=False.
        # (they should always be untrusted).
        # We only allow the link flow for an existing user who already has
        # membership; otherwise we short circuit, because it might be an attempt
        # to hijack membership of another organization.
        membership = None
        if self._app_user and (session_owns_target or is_account_verified):
            membership = organization_service.check_membership_by_id(
                user_id=self._app_user.id, organization_id=self.organization.id
            )
        # A member who is already signed in on this session. Declining the link
        # must not create a second account for them, and an unconfirmed
        # assertion must not complete their SSO session.
        is_signed_in_member = session_owns_target and membership is not None

        if self._app_user and (session_owns_target or is_account_verified):
            if membership is not None:
                # Only complete the SSO login -- which marks the organization's
                # SSO session as satisfied -- once the member has actually
                # confirmed the link, or has proven ownership of the asserted
                # email via the one-time link. Completing it on an unconfirmed
                # assertion would satisfy the organization's SSO requirement
                # without the member's consent.
                if op == "confirm" or is_account_verified:
                    try:
                        self._login(self.user)
                    except self._NotCompletedSecurityChecks:
                        # adding is_account_verified to the check below in order to redirect
                        # to 2fa when the user migrates their idp but has 2fa enabled,
                        # otherwise it would stop them from linking their sso provider
                        if self._has_usable_password() or is_account_verified:
                            if op == "confirm" and isinstance(state, AuthHelperSessionStore):
                                # Remember the member's confirmation, bound to this
                                # exact identity/user/org, so returning from MFA
                                # attaches it without prompting again -- and a
                                # leftover marker can never confirm a different
                                # assertion.
                                state.sso_confirmed = {
                                    "identity_id": str(self.identity["id"]),
                                    "user_id": self.user.id,
                                    "organization_id": self.organization.id,
                                }
                            return self._post_login_redirect()
                        else:
                            is_new_account = True
                    else:
                        if is_account_verified:
                            # They proved ownership of the asserted email via the
                            # one-time email link, so treat the session as
                            # confirmation to attach the identity.
                            op = "confirm"
                # Otherwise fall through to the confirmation page without
                # completing SSO. An active session is not proof that the
                # asserted identity belongs to the member, and the asserted
                # email is presented by the same IdP as the identity, so it
                # cannot stand in for consent either: an unsolicited assertion
                # must not silently bind, or complete SSO for, an identity the
                # member never requested.
            elif is_account_verified:
                op = "confirm"
            else:
                # force them to create a new account
                is_new_account = True
        # without a usable password they can't login, so default to a new account
        elif not self._has_usable_password():
            is_new_account = True

        created_new_user = False
        try:
            if op == "confirm" and (self.request.user.is_authenticated or is_account_verified):
                auth_identity = self.handle_attach_identity()
                if is_account_verified and verification_key:
                    delete_verification_key(verification_key)
            elif op == "confirm":
                logger.info(
                    "sso.login-pipeline.merge-failed",
                    extra={
                        "organization_id": self.organization.id,
                        "email": self.identity.get("email"),
                        "request_user_id": self.request.user.id,
                        "resolved_user_id": self.user.id,
                    },
                )
                messages.add_message(self.request, messages.ERROR, ERR_MERGE_FAILED)
                return self._build_confirmation_response(is_new_account)
            elif op == "newuser":
                if is_signed_in_member:
                    # A signed-in member who declines the link must not get a
                    # second account bound to the asserted identity; abort the
                    # pipeline instead of creating one.
                    return self._cancel_identity_link(state)
                trusted_provider_verified = is_email_verified_by_trusted_provider(
                    self.provider.key, self.identity
                )
                is_trusted = trusted_provider_verified or self._email_verified_via_pending_invite()
                if not is_trusted and _sso_verification_required(self.identity["email"]):
                    return self._send_sso_verification_email_and_redirect(
                        self.identity["email"], state
                    )
                auth_identity = self.handle_new_user(email_verified=is_trusted)
                if trusted_provider_verified:
                    metrics.incr(
                        "auth.signup.verification_email_saved",
                        tags={"signup_method": "sso", "provider": self.provider.key},
                        sample_rate=1.0,
                    )
                created_new_user = True
            elif op is None and self._has_verified_signup_email(state):
                try:
                    auth_identity = self.handle_new_user(email_verified=True)
                except NewUserTransactionFailed:
                    # Nothing durable was created. Reset this so a
                    # resubmitted op=newuser can send a fresh verification
                    # email instead of being stuck: otherwise
                    # verification_email_sent stays True forever for this
                    # pipeline and the retry silently bounces to signup.
                    if isinstance(state, AuthHelperSessionStore):
                        state.verification_email_sent = False
                    raise
                created_new_user = True
            elif op == "login" and not self._logged_in_user:
                # confirm authentication, login
                if self._login_form.is_valid():
                    login_user = self._login_form.get_user()
                    # This page has no step to enter an emailed code.
                    if login_user and is_verification_required(self.request, login_user):
                        message = format_html(
                            str(ERR_LOGIN_BEFORE_LINKING),
                            login_url=reverse("sentry-login"),
                            recover_url=reverse("sentry-account-recover"),
                        )
                        messages.add_message(self.request, messages.ERROR, message)
                        return self._build_confirmation_response(is_new_account)

                    # This flow is special.  If we are going through a 2FA
                    # flow here (login returns False) we want to instruct the
                    # system to return upon completion of the 2fa flow to the
                    # current URL and continue with the dialog.
                    #
                    # If there is no 2fa we don't need to do this and can just
                    # go on.
                    try:
                        # Authenticate only -- do not complete the org's SSO
                        # session yet. The member still has to confirm the link
                        # on the next page; completing SSO here would grant org
                        # access before the identity is linked.
                        self._login(login_user, complete_sso=False)
                    except self._NotCompletedSecurityChecks:
                        return self._post_login_redirect()
                else:
                    auth.log_auth_failure(self.request, self.request.POST.get("username"))
                return self._build_confirmation_response(is_new_account)
            elif op == "cancel":
                return self._cancel_identity_link(state)
            else:
                return self._build_confirmation_response(is_new_account)
        except AuthIdentityUserMismatch:
            messages.add_message(self.request, messages.ERROR, ERR_UID_MISMATCH)
            return HttpResponseRedirect(
                reverse("sentry-auth-organization", args=[self.organization.slug])
            )
        except IntegrityError:
            logger.info(
                "sso.login-pipeline.integrity-error",
                extra={
                    "organization_id": self.organization.id,
                    "email": self.identity.get("email"),
                    "op": op,
                },
            )
            messages.add_message(
                self.request,
                messages.ERROR,
                ERR_IDENTITY_CONFLICT,
            )
            return self._build_confirmation_response(is_new_account)
        except NewUserTransactionFailed as e:
            email = self.identity.get("email")
            cause = e.__cause__
            if isinstance(cause, IntegrityError):
                error_message = ERR_IDENTITY_CONFLICT
            else:
                # IntegrityError here is an expected, benign race (duplicate
                # account). Anything else is unexpected -- capture it so a
                # real regression in this path still becomes a Sentry issue
                # instead of failing quietly behind a generic retry message.
                sentry_sdk.capture_exception(cause)
                error_message = ERR_NEW_USER_SETUP_FAILED
            logger.info(
                "sso.login-pipeline.new-user-transaction-failed",
                extra={
                    "organization_id": self.organization.id,
                    "email_hash": hash_email(email) if email else None,
                    "op": op,
                    "cause": type(cause).__name__ if cause else None,
                },
            )
            messages.add_message(self.request, messages.ERROR, error_message)
            return self._build_confirmation_response(is_new_account)

        return self.complete_and_login(auth_identity, state, is_new_user=created_new_user)

    def complete_and_login(
        self,
        auth_identity: AuthIdentity,
        state: PipelineSessionStore,
        is_new_user: bool = False,
    ) -> HttpResponseRedirect:
        """Log in a user after identity resolution and clean up pipeline state."""
        user = auth_identity.user
        user.backend = settings.AUTHENTICATION_BACKENDS[0]

        try:
            self._login(user)
        except self._NotCompletedSecurityChecks:
            return self._post_login_redirect(is_new_user=is_new_user)

        state.clear()

        if not is_active_superuser(self.request):
            auth.set_active_org(self.request, self.organization.slug)
        return self._post_login_redirect(is_new_user=is_new_user)

    @property
    def provider_name(self) -> str:
        if self.auth_provider:
            return self.auth_provider.provider_name
        else:
            # A blank character is needed to prevent an HTML span from collapsing
            return " "

    def _dispatch_to_confirmation(
        self, is_new_account: bool
    ) -> tuple[User | AnonymousUser | None, str]:
        if self._logged_in_user:
            return self._logged_in_user, "auth-confirm-link"

        if self._app_user and not self._has_usable_password():
            send_one_time_account_confirm_link(
                self._app_user,
                self.organization,
                self.auth_provider,
                self.identity["email"],
                self.identity["id"],
            )
            return self.user, "auth-confirm-account"

        self.request.session.set_test_cookie()
        return None if is_new_account else self.user, "auth-confirm-identity"

    def handle_new_user(self, email_verified: bool = False) -> AuthIdentity:
        auth_identity: AuthIdentity | None = None
        try:
            # This transaction is required to bind the identity to a variable
            # when replication fails. The outbox_context is just to flag
            # that this is an outbox-producing operation.
            with outbox_context(transaction.atomic(router.db_for_write(User))):
                user = User.objects.create(
                    username=uuid4().hex,
                    email=self.identity["email"],
                    name=self.identity.get("name", "")[:200],
                )

                if settings.TERMS_URL and settings.PRIVACY_URL:
                    user.update(flags=F("flags").bitor(User.flags.newsletter_consent_prompt))

                if email_verified:
                    user_email_updated = user_service.verify_user_email(
                        email=self.identity["email"], user_id=user.id
                    )
                    if not user_email_updated:
                        # this is possible but should be very rare
                        email_verified = False
                        user_emails = UserEmail.objects.filter(user_id=user.id)
                        logger.warning(
                            "auth.handle_new_user.user_service.verify_user_email_failed",
                            extra={
                                "user_id": user.id,
                                "email_hash": hash_email(self.identity["email"]),
                                "num_user_emails": user_emails.count(),
                                "num_verified_user_emails": user_emails.filter(
                                    is_verified=True
                                ).count(),
                            },
                        )

                try:
                    auth_identity = AuthIdentity.objects.get(
                        auth_provider=self.auth_provider,
                        ident=self.identity["id"],
                    )
                    # Use AuthIdentity's custom .update() to log field changes.
                    auth_identity.update(user=user, data=self.identity.get("data", {}))
                except AuthIdentity.DoesNotExist:
                    auth_identity = AuthIdentity.objects.create(
                        auth_provider=self.auth_provider,
                        user=user,
                        ident=self.identity["id"],
                        data=self.identity.get("data", {}),
                    )
        except (OutboxDatabaseError, OutboxFlushError) as e:
            if auth_identity is None:
                raise NewUserTransactionFailed from e

            # Guard against replication fanout failures. The user and identity
            # have been created, and their outboxes have been committed alongside
            # them, guaranteeing that they will eventually be valid in all regions.
            logger.warning(
                "auth.handle_new_user.outbox-flush-failure",
                extra={
                    "organization_id": self.organization.id,
                    "user_id": user.id,
                    "auth_identity_id": auth_identity.id,
                },
                exc_info=True,
            )
        except Exception as e:
            raise NewUserTransactionFailed from e

        if not email_verified:
            user.send_confirm_emails(is_new_user=True)
        provider = self.auth_provider.provider if self.auth_provider else None
        user_signup.send_robust(
            sender=self.handle_new_user,
            user=user,
            source="sso",
            provider=provider,
            referrer=self.referrer,
        )

        self._handle_new_membership(auth_identity)

        return auth_identity


class AuthHelper(Pipeline[AuthProvider, AuthHelperSessionStore]):
    """
    Helper class which is passed into AuthView's.

    Designed to link provider and views as well as manage the state and
    pipeline. The pipeline is optional, in case can be done

    Auth has several flows:

    1. The user is going through provider setup, thus enforcing that they link
       their current account to the new auth identity.
    2. The user is anonymous and creating a brand new account.
    3. The user is anonymous and logging into an existing account.
    4. The user is anonymous and creating a brand new account, but may have an
       existing account that should/could be merged.
    5. The user is authenticated and creating a new identity, thus associating
       it with their current account.
    6. The user is authenticated and creating a new identity, but not linking
       it with their account (thus creating a new account).
    """

    pipeline_name = "pipeline"
    provider_model_cls = AuthProvider
    session_store_cls = AuthHelperSessionStore

    @classmethod
    def get_for_request(cls, request: HttpRequest) -> AuthHelper | None:
        req_state = cls.unpack_state(request)
        if not req_state:
            return None

        if not req_state.organization:
            logging.info("Invalid SSO data found")
            return None

        # NOTE: pulling custom pipeline state (see get_initial_state)
        flow = req_state.state.flow
        referrer = req_state.state.referrer

        return cls(
            auth_provider=req_state.provider_model,
            flow=flow,
            organization=req_state.organization,
            provider_key=req_state.provider_key,
            referrer=referrer,
            request=request,
        )

    def __init__(
        self,
        request: HttpRequest,
        organization: RpcOrganization,
        flow: int,
        auth_provider: AuthProvider | None = None,
        provider_key: str | None = None,
        referrer: str | None = "in-app",
    ) -> None:
        assert provider_key or auth_provider
        self.flow = flow
        self.referrer = referrer

        # TODO: Resolve inconsistency with nullable provider_key.
        # Tagging with "type: ignore" because the superclass requires provider_key to
        # be non-nullable. We get away with it because super().__init__ only passes
        # provider_key to get_provider, and our get_provider override accepts a null
        # provider_key. But it technically violates the type contract and we'll need
        # to change the superclass to accommodate this one.
        super().__init__(request, provider_key, organization, auth_provider)  # type: ignore[arg-type]

        # Override superclass's type hints to be narrower
        self.organization: RpcOrganization = self.organization

    def _get_provider(self, provider_key: str | None) -> Provider:
        if self.provider_model:
            return self.provider_model.get_provider()
        elif provider_key:
            return manager.get(provider_key)
        else:
            raise NotImplementedError

    @cached_property
    def provider(self) -> Provider:
        ret = self._get_provider(self._provider_key)
        ret.set_pipeline(self)
        ret.update_config(self.config)
        return ret

    def get_pipeline_views(self) -> Sequence[AuthView]:
        assert isinstance(self.provider, Provider)
        if self.flow == FLOW_LOGIN:
            return self.provider.get_auth_pipeline()
        elif self.flow == FLOW_SETUP_PROVIDER:
            return self.provider.get_setup_pipeline()
        else:
            raise NotImplementedError

    def is_valid(self) -> bool:
        return super().is_valid() and self.state.flow in (FLOW_LOGIN, FLOW_SETUP_PROVIDER)

    def get_initial_state(self) -> Mapping[str, Any]:
        state = dict(super().get_initial_state())
        state.update({"flow": self.flow, "referrer": self.referrer})
        return state

    def resolve_identity(self) -> Mapping[str, Any]:
        """Fetch pipeline state, validate provider, and build identity.

        Raises PipelineStateExpired if state is missing/expired,
        ProviderMismatch if the pipeline provider doesn't match the org's auth provider,
        IdentityNotValid if the provider can't build a valid identity.
        """
        data: Mapping[str, Any] | None = self.fetch_state()
        if not data:
            raise PipelineStateExpired()

        # Check for provider mismatch - user authenticated with a different
        # provider than what the organization requires. Can happen when a user
        # has multiple SSO sessions in different tabs.
        provider_key = data.get("provider_key")
        if (
            self.state.flow == FLOW_LOGIN
            and self.provider_model
            and provider_key
            and provider_key != self.provider_model.provider
        ):
            raise ProviderMismatch(actual=provider_key, expected=self.provider_model.provider)

        return self.provider.build_identity(data)

    def finish_pipeline(self) -> HttpResponseBase:
        try:
            identity = self.resolve_identity()
        except PipelineStateExpired:
            return self.error(ERR_INVALID_IDENTITY)
        except ProviderMismatch as e:
            return self._handle_provider_mismatch(
                provider_key=e.actual,
                expected_provider_key=e.expected,
            )
        except IdentityNotValid as error:
            return self.error(str(error) or ERR_INVALID_IDENTITY)

        if self.state.flow == FLOW_LOGIN:
            # create identity and authenticate the user
            response = self._finish_login_pipeline(identity)
        elif self.state.flow == FLOW_SETUP_PROVIDER:
            # Configuring the SSO Auth provider
            response = self._finish_setup_pipeline(identity)
        else:
            raise Exception(f"Unrecognized flow value: {self.state.flow}")

        return response

    def _handle_provider_mismatch(
        self,
        provider_key: str,
        expected_provider_key: str,
    ) -> HttpResponseRedirect:
        """
        Handle when user authenticated with a different provider than required.

        This happens when a user starts SSO for an org (e.g., "sentry" which requires Okta)
        but authenticates with a different provider (e.g., Google). We redirect them back
        to the org's login page to use the correct SSO provider.
        """
        logger.info(
            "sso.provider-mismatch",
            extra={
                "organization_id": self.organization.id,
                "expected_provider": expected_provider_key,
                "actual_provider": provider_key,
            },
        )

        metrics.incr(
            "sso.provider_mismatch",
            tags={
                "expected_provider": expected_provider_key,
                "actual_provider": provider_key,
            },
        )

        # Clear the invalid pipeline state
        self.clear_session()

        expected_name = getattr(self.provider, "name", expected_provider_key)
        messages.add_message(
            self.request,
            messages.WARNING,
            f"This organization requires {expected_name} SSO. Please sign in with your organization's SSO provider.",
        )

        # Redirect to org-specific login to initiate correct SSO
        redirect_uri = reverse("sentry-auth-organization", args=[self.organization.slug])
        return HttpResponseRedirect(redirect_uri)

    def auth_handler(self, identity: Mapping[str, Any]) -> AuthIdentityHandler:
        assert self.provider_model is not None
        return AuthIdentityHandler(
            auth_provider=self.provider_model,
            provider=self.provider,
            organization=self.organization,
            request=self.request,
            identity=identity,
            referrer=self.referrer,
        )

    def _finish_login_pipeline(self, identity: Mapping[str, Any]) -> HttpResponse:
        """
        The login flow executes both with anonymous and authenticated users.

        Upon completion a few branches exist:

        If the identity is already linked, the user should be logged in
        and redirected immediately.

        Otherwise, the user is presented with a confirmation window. That window
        will show them the new account that will be created, and if they're
        already authenticated an optional button to associate the identity with
        their account.
        """
        auth_provider = self.provider_model
        assert auth_provider is not None
        user_id = identity["id"]

        lock = locks.get(
            f"sso:auth:{auth_provider.id}:{md5_text(user_id).hexdigest()}",
            duration=5,
            name="sso_auth",
        )
        with TimedRetryPolicy(5)(lock.acquire):
            try:
                auth_identity = AuthIdentity.objects.select_related("user").get(
                    auth_provider=auth_provider, ident=user_id
                )
            except AuthIdentity.DoesNotExist:
                auth_identity = None

            # Handle migration of identity keys
            # Context - when google oauth was initially created, the auth_identity key was simply
            # the provider email. This can cause issues if the customer changes their domain name,
            # and now their email is different and they're locked out of their account.
            # This logic updates their id to the provider id instead.
            if not auth_identity and isinstance(user_id, MigratingIdentityId):
                try:
                    auth_identity = AuthIdentity.objects.select_related("user").get(
                        auth_provider=auth_provider, ident=user_id.legacy_id
                    )
                    auth_identity.update(ident=user_id.id)
                except AuthIdentity.DoesNotExist:
                    auth_identity = None

            auth_handler = self.auth_handler(identity)
            if not auth_identity:
                return auth_handler.handle_unknown_identity(self.state)

            # If the User attached to this AuthIdentity is not active,
            # always route through handle_unknown_identity which enforces
            # email verification, membership validation, and user confirmation.
            if not auth_identity.user.is_active:
                logger.info(
                    "sso.login-pipeline.inactive-user-identity",
                    extra={
                        "auth_identity_id": auth_identity.id,
                        "inactive_user_id": auth_identity.user_id,
                        "request_user_authenticated": self.request.user.is_authenticated,
                        "organization_id": self.organization.id,
                    },
                )
                return auth_handler.handle_unknown_identity(self.state)

            if getattr(auth_identity.user, "is_suspended", False):
                logger.info(
                    "sso.login-pipeline.suspended-user",
                    extra={
                        "auth_identity_id": auth_identity.id,
                        "user_id": auth_identity.user_id,
                        "organization_id": self.organization.id,
                        "ip_address": self.request.META.get("REMOTE_ADDR"),
                    },
                )
                auth.record_suspended_user_rejection("sso_finish")
                return self.error(ERR_USER_SUSPENDED)

            try:
                return auth_handler.handle_existing_identity(self.state, auth_identity)
            except IntegrityError:
                logger.info(
                    "sso.login-pipeline.integrity-error",
                    extra={
                        "organization_id": self.organization.id,
                        "email": identity.get("email"),
                        "auth_identity_id": auth_identity.id,
                    },
                )
                return self.error(ERR_IDENTITY_CONFLICT)

    def _finish_setup_pipeline(self, identity: Mapping[str, Any]) -> HttpResponseRedirect:
        """
        the setup flow here is configuring SSO for an organization.
        It does that by creating the auth provider as well as an OrgMember identity linked to the active user
        """
        request = self.request
        if not request.user.is_authenticated:
            return self.error(ERR_NOT_AUTHED)

        if request.user.id != self.state.uid:
            return self.error(ERR_UID_MISMATCH)

        data = self.fetch_state()
        config = self.provider.build_config(state=data)

        om = organization_service.check_membership_by_id(
            organization_id=self.organization.id, user_id=request.user.id
        )
        if om is None:
            return self.error(ERR_UID_MISMATCH)

        # disable require 2FA for the organization
        # since only SSO or require 2FA can be enabled
        self.disable_2fa_required()

        self.provider_model = AuthProvider.objects.create(
            organization_id=self.organization.id, provider=self.provider.key, config=config
        )

        self.auth_handler(identity).handle_attach_identity(om)

        auth.mark_sso_complete(request, self.organization.id)

        organization_service.schedule_signal(
            sso_enabled,
            organization_id=self.organization.id,
            args=dict(
                user_id=request.user.id,
                provider=self.provider.key,
            ),
        )

        log_service.record_audit_log(
            event=AuditLogEvent(
                organization_id=self.organization.id,
                actor_user_id=request.user.id,
                ip_address=request.META["REMOTE_ADDR"],
                target_object_id=self.provider_model.id,
                event_id=audit_log.get_event_id("SSO_ENABLE"),
                data=self.provider_model.get_audit_log_data(),
            )
        )

        email_missing_links_control.delay(self.organization.id, request.user.id, self.provider.key)

        messages.add_message(self.request, messages.SUCCESS, OK_SETUP_SSO)

        self.clear_session()

        next_uri = reverse(
            "sentry-organization-auth-provider-settings", args=[self.organization.slug]
        )
        return HttpResponseRedirect(next_uri)

    def error(self, message: str | _StrPromise) -> HttpResponseRedirect:
        redirect_uri = "/"

        if self.state.flow == FLOW_LOGIN:
            # create identity and authenticate the user
            redirect_uri = reverse("sentry-auth-organization", args=[self.organization.slug])

        elif self.state.flow == FLOW_SETUP_PROVIDER:
            redirect_uri = reverse(
                "sentry-organization-auth-settings", args=[self.organization.slug]
            )

        if redirect_uri == "/":
            metrics.incr(
                "sso.error",
                tags={
                    "flow": self.state.flow,
                    "provider": self.provider.key,
                },
                skip_internal=False,
                sample_rate=1.0,
            )
        else:
            metrics.incr(
                "sso.exit",
                tags={
                    "flow": self.state.flow,
                    "provider": self.provider.key,
                },
                skip_internal=False,
                sample_rate=1.0,
            )

        # NOTE: Does NOT necessarily indicate a login _failure_
        logger.warning(
            "sso.login-pipeline.error",
            extra={
                "flow": self.state.flow,
                "provider": self.provider.key,
                "error_message": message,
                "organization_id": self.organization.id if self.organization else None,
            },
        )

        messages.add_message(self.request, messages.ERROR, f"Authentication error: {message}")

        return HttpResponseRedirect(redirect_uri)

    def disable_2fa_required(self) -> None:
        require_2fa = self.organization.flags.require_2fa

        if not require_2fa:
            return

        organization_service.update_flags(
            organization_id=self.organization.id,
            flags=RpcOrganizationFlagsUpdate(require_2fa=False),
        )

        logger.info(
            "Require 2fa disabled during sso setup", extra={"organization_id": self.organization.id}
        )
        create_audit_entry(
            request=self.request,
            organization=self.organization,
            target_object=self.organization.id,
            event=audit_log.get_event_id("ORG_EDIT"),
            data={"require_2fa": "to False when enabling SSO"},
        )


CHANNEL_PROVIDER_MAP = {ChannelName.FLY_IO.value: FlyOAuth2Provider}
