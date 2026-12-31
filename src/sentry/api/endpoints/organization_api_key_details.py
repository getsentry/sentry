from typing import cast

from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import audit_log
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.authentication import SessionNoAuthTokenAuthentication
from sentry.api.base import control_silo_endpoint
from sentry.api.bases.organization import (
    ControlSiloOrganizationEndpoint,
    OrganizationAdminPermission,
)
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.permissions import DisallowViewerContextUser
from sentry.api.serializers import serialize
from sentry.api.utils import to_valid_int_id
from sentry.conf.server import SENTRY_SCOPES
from sentry.models.apikey import ApiKey
from sentry.organizations.services.organization.model import RpcOrganization


class ApiKeySerializer(serializers.ModelSerializer[ApiKey]):
    class Meta:
        model = ApiKey
        fields = ("label", "scope_list", "allowed_origins")

    def validate_scope_list(self, value: list[str]) -> list[str]:
        invalid_scopes = set(value) - SENTRY_SCOPES
        if invalid_scopes:
            raise serializers.ValidationError(
                f"Invalid scopes: {', '.join(sorted(invalid_scopes))}"
            )
        return value


@control_silo_endpoint
class OrganizationApiKeyDetailsEndpoint(ControlSiloOrganizationEndpoint):
    owner = ApiOwner.FOUNDATIONS
    publish_status = {
        "DELETE": ApiPublishStatus.PRIVATE,
        "GET": ApiPublishStatus.PRIVATE,
        "PUT": ApiPublishStatus.PRIVATE,
    }
    # An org API key is bound to the organization, not to the caller, so it keeps working
    # after the caller's own credentials are revoked. Its secret is also shown in full and it
    # may hold any scope. Managing one is therefore limited to a browser session: a token
    # (even a privileged user token) cannot read, modify, or delete these long-lived keys. A
    # viewer context (a service acting for a user) is signed in as a session, so it is refused too.
    authentication_classes = (SessionNoAuthTokenAuthentication,)
    permission_classes = (OrganizationAdminPermission, DisallowViewerContextUser)
    requires_user = True

    def convert_args(
        self, request: Request, api_key_id: str, *args: object, **kwargs: object
    ) -> tuple[tuple[object, ...], dict[str, object]]:
        args, kwargs = super().convert_args(request, *args, **kwargs)
        organization = cast(RpcOrganization, kwargs["organization"])
        validated_api_key_id = to_valid_int_id("api_key_id", api_key_id, raise_404=True)
        try:
            kwargs["api_key"] = ApiKey.objects.get(
                id=validated_api_key_id, organization_id=organization.id
            )
        except ApiKey.DoesNotExist:
            raise ResourceDoesNotExist

        return (args, kwargs)

    def get(self, request: Request, api_key: ApiKey, **kwargs: object) -> Response:
        """
        Retrieves API Key details
        `````````````````````````

        :pparam string organization_id_or_slug: the id or slug of the organization the
                                          team belongs to.
        :pparam string api_key_id: the ID of the api key to delete
        :auth: required
        """
        return Response(serialize(api_key, request.user))

    def put(
        self,
        request: Request,
        api_key: ApiKey,
        organization: RpcOrganization,
        **kwargs: object,
    ) -> Response:
        """
        Update an API Key
        `````````````````

        :pparam string organization_id_or_slug: the id or slug of the organization the
                                          team belongs to.
        :pparam string api_key_id: the ID of the api key to delete
        :param string label: the new label for the api key
        :param array scope_list: an array of scopes available for api key
        :param string allowed_origins: list of allowed origins
        :auth: required
        """
        serializer = ApiKeySerializer(api_key, data=request.data, partial=True)

        if serializer.is_valid():
            api_key = serializer.save()

            self.create_audit_entry(
                request=request,
                organization=organization,
                target_object=api_key.id,
                event=audit_log.get_event_id("APIKEY_EDIT"),
                data=api_key.get_audit_log_data(),
            )

            return Response(serialize(api_key, request.user))

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(
        self,
        request: Request,
        api_key: ApiKey,
        organization: RpcOrganization,
        **kwargs: object,
    ) -> Response:
        """
        Deletes an API Key
        ``````````````````

        :pparam string organization_id_or_slug: the id or slug of the organization the
                                          team belongs to.
        :pparam string api_key_id: the ID of the api key to delete
        :auth: required
        """
        api_key_id = api_key.id
        audit_data = api_key.get_audit_log_data()

        api_key.delete()

        self.create_audit_entry(
            request,
            organization=organization,
            target_object=api_key_id,
            event=audit_log.get_event_id("APIKEY_REMOVE"),
            data=audit_data,
        )

        return Response(status=status.HTTP_204_NO_CONTENT)
