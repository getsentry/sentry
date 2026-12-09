from __future__ import annotations

from typing import Any

import pytest

from sentry.integrations.bitbucket.forge.configure_link_endpoint import (
    FORGE_CONFIGURE_LINK_SALT,
    build_forge_configure_link,
)
from sentry.integrations.bitbucket.forge.pipeline import BitbucketInitialDataSerializer
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import control_silo_test
from sentry.utils.signing import sign

WORKSPACE_UUID = "{b7ea02c9-0871-4858-a2a6-a190d7de977c}"


@control_silo_test
class BitbucketInitialDataSerializerTest(TestCase):
    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        serializer = BitbucketInitialDataSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        return dict(serializer.validated_data)

    def test_connect_installs_send_no_link(self) -> None:
        assert self.validate({}) == {}

    def test_binds_forge_integration_from_link(self) -> None:
        metadata = {"domain_name": "bitbucket.org/acme", "forge": {"installation_id": "abc"}}
        self.create_provider_integration(
            provider="bitbucket", external_id=WORKSPACE_UUID, metadata=metadata
        )
        signed_params = build_forge_configure_link(WORKSPACE_UUID).split("signed_params=")[1]

        assert self.validate({"signedParams": signed_params}) == {
            "external_id": WORKSPACE_UUID,
            "metadata": metadata,
            "forge_link": True,
        }

    def test_rejects_bad_links(self) -> None:
        # Not a Forge integration.
        self.create_provider_integration(
            provider="bitbucket", external_id=WORKSPACE_UUID, metadata={}
        )
        signed = sign(salt=FORGE_CONFIGURE_LINK_SALT, external_id=WORKSPACE_UUID)
        for signed_params in (signed, "tampered", sign(salt="other", external_id=WORKSPACE_UUID)):
            with pytest.raises(Exception):
                self.validate({"signedParams": signed_params})
