from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

from django.forms import Form
from django.http.request import HttpRequest
from django.http.response import HttpResponseBase
from django.urls import reverse

from sentry import audit_log
from sentry.auth.helper import AuthHelper
from sentry.auth.providers.saml2.forms import (
    AttributeMappingForm,
    SAMLForm,
    URLMetadataForm,
    XMLMetadataForm,
    process_metadata,
)
from sentry.auth.services.auth import RpcAuthProvider, auth_service
from sentry.auth.sso_trust import can_manage_sso_trust
from sentry.auth.view import AuthView
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.plugins.base.response import DeferredResponse
from sentry.utils.audit import create_audit_entry
from sentry.utils.http import absolute_uri


def _cert_fingerprint(cert: str) -> str:
    return hashlib.sha256("".join(cert.split()).encode()).hexdigest()


def _idp_trust_changes(
    old_idp: Mapping[str, Any],
    new_idp: Mapping[str, Any],
    old_mapping: Mapping[str, Any],
    new_mapping: Mapping[str, Any],
) -> dict[str, str]:
    """Describe IdP trust changes for the SSO_EDIT audit entry.

    The certificate is recorded as a SHA-256 fingerprint so the entry stays short and
    old and new values can be compared.
    """
    changes: dict[str, str] = {}
    for key in ("entity_id", "sso_url", "slo_url"):
        if old_idp.get(key, "") != new_idp.get(key, ""):
            changes[key] = f"from {old_idp.get(key, '')} to {new_idp.get(key, '')}"
    old_cert = old_idp.get("x509cert", "")
    new_cert = new_idp.get("x509cert", "")
    if _cert_fingerprint(old_cert) != _cert_fingerprint(new_cert):
        changes["x509cert_sha256"] = (
            f"from {_cert_fingerprint(old_cert)} to {_cert_fingerprint(new_cert)}"
        )
    for key in sorted(set(old_mapping) | set(new_mapping)):
        if old_mapping.get(key, "") != new_mapping.get(key, ""):
            changes[f"attribute_mapping.{key}"] = (
                f"from {old_mapping.get(key, '')} to {new_mapping.get(key, '')}"
            )
    return changes


def saml2_configure_view(
    request: HttpRequest, organization: RpcOrganization, provider: RpcAuthProvider
) -> DeferredResponse:
    sp_metadata_url = absolute_uri(
        reverse("sentry-auth-organization-saml-metadata", args=[organization.slug])
    )

    # Only org:admin may change which IdP the organization trusts (see
    # sentry.auth.sso_trust). Everyone else gets a read-only view, and anything they
    # submit is ignored.
    can_edit = can_manage_sso_trust(request)

    if request.method != "POST" or not can_edit:
        saml_form = SAMLForm(provider.config["idp"])
        attr_mapping_form = AttributeMappingForm(provider.config["attribute_mapping"])
    else:
        saml_form = SAMLForm(request.POST)
        attr_mapping_form = AttributeMappingForm(request.POST)
        if saml_form.is_valid() and attr_mapping_form.is_valid():
            changes = _idp_trust_changes(
                provider.config.get("idp", {}),
                saml_form.cleaned_data,
                provider.config.get("attribute_mapping", {}),
                attr_mapping_form.cleaned_data,
            )
            if changes:
                provider.config["idp"] = saml_form.cleaned_data
                provider.config["attribute_mapping"] = attr_mapping_form.cleaned_data
                auth_service.update_provider_config(
                    organization_id=organization.id,
                    auth_provider_id=provider.id,
                    config=provider.config,
                )
                create_audit_entry(
                    request,
                    organization_id=organization.id,
                    target_object=provider.id,
                    event=audit_log.get_event_id("SSO_EDIT"),
                    data=changes,
                )

    if not can_edit:
        for form in (saml_form, attr_mapping_form):
            for field in form.fields.values():
                field.disabled = True

    return DeferredResponse(
        "sentry_auth_saml2/configure.html",
        {
            "sp_metadata_url": sp_metadata_url,
            "forms": {"saml": saml_form, "attrs": attr_mapping_form},
        },
    )


class SelectIdP(AuthView):
    def handle(self, request: HttpRequest, pipeline: AuthHelper) -> HttpResponseBase:
        op = "url"

        forms: dict[str, Form | None] = {
            "url": URLMetadataForm(),
            "xml": XMLMetadataForm(),
            "idp": SAMLForm(),
        }

        if "action_save" in request.POST:
            op = request.POST["action_save"]
            form_from_forms = forms[op]
            if form_from_forms is None:
                forms[op] = None
            else:
                form_cls = form_from_forms.__class__
                forms[op] = process_metadata(form_cls, request, pipeline)

        # process_metadata will return None when the action was successful and
        # data was bound to the pipeline.
        if not forms[op]:
            return pipeline.next_step()

        return self.respond("sentry_auth_saml2/select-idp.html", {"op": op, "forms": forms})


class MapAttributes(AuthView):
    def handle(self, request: HttpRequest, pipeline: AuthHelper) -> HttpResponseBase:
        if "save_mappings" not in request.POST:
            form = AttributeMappingForm()
        else:
            form = AttributeMappingForm(request.POST)
            if form.is_valid():
                pipeline.bind_state("attribute_mapping", form.cleaned_data)
                return pipeline.next_step()

        return self.respond("sentry_auth_saml2/map-attributes.html", {"form": form})
