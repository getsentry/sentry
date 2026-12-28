from __future__ import annotations

from sentry.auth.services.auth import (
    RpcApiKey,
    RpcApiToken,
    RpcAuthIdentity,
    RpcAuthProvider,
    RpcAuthProviderFlags,
)
from sentry.models.apikey import ApiKey
from sentry.models.apiorganizationgrant import get_organization_grants
from sentry.models.apitoken import ApiToken
from sentry.models.authidentity import AuthIdentity
from sentry.models.authidentityreplica import AuthIdentityReplica
from sentry.models.authprovider import AuthProvider
from sentry.models.authproviderreplica import AuthProviderReplica


def _serialize_auth_provider_flags(ap: AuthProvider) -> RpcAuthProviderFlags:
    return RpcAuthProviderFlags.serialize_by_field_name(ap.flags, value_transform=bool)


def serialize_auth_provider(ap: AuthProvider) -> RpcAuthProvider:
    return RpcAuthProvider(
        id=ap.id,
        organization_id=ap.organization_id,
        provider=ap.provider,
        flags=_serialize_auth_provider_flags(ap),
        config=ap.config,
        default_role=ap.default_role,
        default_global_access=ap.default_global_access,
    )


def serialize_auth_provider_replica(ap: AuthProviderReplica) -> RpcAuthProvider:
    return RpcAuthProvider(
        id=ap.auth_provider_id,
        provider=ap.provider,
        flags=RpcAuthProviderFlags(
            allow_unlinked=ap.allow_unlinked,
            scim_enabled=ap.scim_enabled,
        ),
        config=ap.config,
        default_role=ap.default_role,
        default_global_access=ap.default_global_access,
    )


def serialize_auth_identity(ai: AuthIdentity) -> RpcAuthIdentity:
    return RpcAuthIdentity(
        id=ai.id,
        user_id=ai.user_id,
        auth_provider_id=ai.auth_provider_id,
        ident=ai.ident,
        data=ai.data,
        last_verified=ai.last_verified,
    )


def serialize_auth_identity_replica(ai: AuthIdentityReplica) -> RpcAuthIdentity:
    return RpcAuthIdentity(
        id=ai.auth_identity_id,
        user_id=ai.user_id,
        auth_provider_id=ai.auth_provider_id,
        ident=ai.ident,
        data=ai.data,
        last_verified=ai.last_verified,
    )


def serialize_api_key(ak: ApiKey) -> RpcApiKey:
    return RpcApiKey(
        id=ak.id,
        organization_id=ak.organization_id,
        key=ak.key,
        status=ak.status,
        allowed_origins=list(ak.get_allowed_origins()),
        label=ak.label,
        scope_list=ak.get_scopes(),
    )


def serialize_api_token(at: ApiToken) -> RpcApiToken:
    grants = get_organization_grants(at)
    return RpcApiToken(
        id=at.id,
        user_id=at.user_id,
        application_id=at.application_id,
        organization_id=at.organization_id,
        scoping_organization_id=at.scoping_organization_id,
        application_is_active=at.application is None or at.application.is_active,
        token=at.token,
        hashed_token=at.hashed_token,
        expires_at=at.expires_at,
        allowed_origins=list(at.get_allowed_origins()),
        scope_list=at.get_scopes(),
        organization_ids=(None if grants is None else [grant.organization_id for grant in grants]),
        sso_identity_ids=[
            grant.sso_identity_id for grant in grants or () if grant.sso_identity_id is not None
        ],
    )
