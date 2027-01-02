from enum import Enum
from typing import TypedDict

SCIM_API_LIST = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
SCIM_SCHEMA_USER = "urn:ietf:params:scim:schemas:core:2.0:User"
SCIM_SCHEMA_GROUP = "urn:ietf:params:scim:schemas:core:2.0:Group"
SCIM_SCHEMA_SERVICE_PROVIDER_CONFIG = "urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"
SCIM_SCHEMA_RESOURCE_TYPE = "urn:ietf:params:scim:schemas:core:2.0:ResourceType"
SCIM_SCHEMA_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Schema"
ERR_ONLY_OWNER = "You cannot remove the only remaining owner of the organization."

SCIM_API_ERROR = "urn:ietf:params:scim:api:messages:2.0:Error"
SCIM_API_PATCH = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
SCIM_COUNT = 100


class SCIMErrorResponse(TypedDict, total=False):
    """SCIM-specific error envelope: `{"schemas": [...], "detail": "..."}`
    plus optional `scimType` per RFC 7644. The shape diverges from DRF's
    `{"detail": ...}` because SCIM clients (IDPs) expect this exact format."""

    schemas: list[str]
    detail: str
    scimType: str


SCIM_404_USER_RES = {
    "schemas": [SCIM_API_ERROR],
    "status": "404",
    "detail": "User not found.",
}

SCIM_404_GROUP_RES = {
    "schemas": [SCIM_API_ERROR],
    "status": "404",
    "detail": "Group not found.",
}

SCIM_400_INVALID_ORGROLE = "Invalid organization role."

SCIM_409_USER_EXISTS = "User already exists in the database."

SCIM_400_INVALID_FILTER = {
    "schemas": [SCIM_API_ERROR],
    "status": "400",
    "scimType": "invalidFilter",
}

SCIM_400_INTEGRITY_ERROR = {
    "schemas": [SCIM_API_ERROR],
    "status": "400",
    "detail": "Database Integrity Error.",
}

SCIM_400_TOO_MANY_PATCH_OPS_ERROR = {
    "schemas": [SCIM_API_ERROR],
    "status": "400",
    "detail": "Too many patch ops sent, limit is 100.",
}

SCIM_400_UNSUPPORTED_ATTRIBUTE = {
    "schemas": [SCIM_API_ERROR],
    "status": "400",
    "detail": "Invalid Replace attr. Only displayName and members supported.",
}

SCIM_400_INVALID_PAYLOAD = {
    "schemas": [SCIM_API_ERROR],
    "status": "400",
    "detail": "Invalid SCIM payload.",
}

SCIM_400_INVALID_PATCH = "Invalid Patch Operation."


class TeamPatchOps(str, Enum):
    ADD = "add"
    REMOVE = "remove"
    REPLACE = "replace"


class MemberPatchOps(str, Enum):
    ADD = "add"
    REPLACE = "replace"


SCIM_SCHEMA_ENTERPRISE_USER = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"

# User attributes from RFC 7643 sections 3 and 4.1 that Sentry does not store or that are
# read-only. Microsoft Entra ID patches some on every sync, and Okta includes the ID.
SCIM_IGNORED_USER_ATTRIBUTES = frozenset(
    {
        "addresses",
        "displayname",
        "emails",
        "entitlements",
        "externalid",
        "groups",
        "id",
        "ims",
        "locale",
        "meta",
        "name",
        "nickname",
        "phonenumbers",
        "photos",
        "preferredlanguage",
        "profileurl",
        "roles",
        "schemas",
        "timezone",
        "title",
        "username",
        "usertype",
        "x509certificates",
    }
)
