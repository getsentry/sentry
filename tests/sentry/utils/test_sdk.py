from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
import sentry_sdk.scope
from django.conf import settings
from django.db import OperationalError
from django.http import HttpRequest
from django.test import RequestFactory, override_settings
from rest_framework.request import Request
from sentry_sdk import Scope
from sentry_sdk.types import Event, Log, SpanJSON

from sentry.db.postgres import savepoint_overflow
from sentry.models.organization import Organization
from sentry.testutils.cases import TestCase
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.utils import sdk
from sentry.utils.sdk import (
    bind_ambiguous_org_context,
    bind_organization_context,
    capture_exception_with_scope_check,
    check_current_scope_transaction,
    check_tag_for_scope_bleed,
    merge_context_into_scope,
    sdk_logger,
)


@contextlib.contextmanager
def patch_isolation_scope() -> Iterator[Scope]:
    """
    Generates and yields new Scope object, and patches sentry.utils.sdk.Scope.get_isolation_scope to return the same
    scope within the context manager.
    """
    scope = Scope(ty=sentry_sdk.scope.ScopeType.ISOLATION)
    with patch("sentry.utils.sdk.Scope.get_isolation_scope") as mock_get_isolation_scope:
        mock_get_isolation_scope.return_value = scope

        yield scope


@pytest.mark.parametrize(
    "path",
    [
        "/api/0/organizations/org-slug/ai-conversations/",
        "/api/0/organizations/org-slug/ai-conversations/conversation-id/",
        "/api/0/organizations/another-org/agents/conversations/",
        "/api/0/organizations/another-org/agents/conversations/conversation-id/",
    ],
)
def test_ai_conversation_routes_are_fully_sampled(path: str) -> None:
    assert (
        sdk.traces_sampler(
            {
                "wsgi_environ": {"PATH_INFO": path},
                "parent_sampled": False,
            }
        )
        == 1.0
    )


@pytest.mark.parametrize(
    ("user_agent", "parent_sampled", "expected"),
    [
        ("sentry-cli/0.50.0 (linux-x64) node/24.22.3", True, 0.25),
        ("sentry-cli/2.58.6 webpack-plugin/5.3.0", True, 0.25),
        ("sentry-cli/2.58.6 webpack-plugin/5.3.0", False, False),
        ("Mozilla/5.0", True, True),
    ],
)
def test_cli_traces_are_downsampled(
    user_agent: str, parent_sampled: bool, expected: float | bool
) -> None:
    with override_settings(SENTRY_CLI_APM_SAMPLING=0.25):
        assert (
            sdk.traces_sampler(
                {
                    "wsgi_environ": {
                        "PATH_INFO": "/api/0/organizations/org-slug/chunk-upload/",
                        "HTTP_USER_AGENT": user_agent,
                    },
                    "parent_sampled": parent_sampled,
                }
            )
            == expected
        )


@pytest.mark.parametrize(
    "attributes",
    [
        {"sentry.message.template": "New partitions assigned: %r"},
        {"sentry.message.template": {"type": "string", "value": "New partitions assigned: %r"}},
    ],
)
def test_before_send_log_filters_partition_assignments(attributes: dict[str, Any]) -> None:
    log = cast(Log, {"attributes": attributes})
    with patch("sentry.utils.sdk.in_random_rollout", return_value=True):
        assert sdk.before_send_log(log, {}) is None


def test_before_send_log_keeps_other_messages() -> None:
    log = cast(Log, {"attributes": {"sentry.message.template": "Request processed"}})
    with patch("sentry.utils.sdk.in_random_rollout", return_value=True):
        assert sdk.before_send_log(log, {}) is log


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, {}),
        ("", {}),
        (
            "k8s.pod.name=web-abc,k8s.namespace.name=default,cloud.provider=gcp",
            {"k8s.pod.name": "web-abc", "k8s.namespace.name": "default", "cloud.provider": "gcp"},
        ),
        (" k8s.node.name = node-1 , ", {"k8s.node.name": "node-1"}),
        ("k8s.cluster.name=a%2Cb%3Dc", {"k8s.cluster.name": "a,b=c"}),
        ("novalue,=nokey,empty=,k8s.job.name=job", {"k8s.job.name": "job"}),
    ],
)
def test_parse_otel_resource_attributes(raw: str | None, expected: dict[str, str]) -> None:
    assert sdk._parse_otel_resource_attributes(raw) == expected


def test_set_resource_attributes_on_global_scope() -> None:
    global_scope = Scope(ty=sentry_sdk.scope.ScopeType.GLOBAL)
    with (
        patch.dict(
            os.environ,
            {"OTEL_RESOURCE_ATTRIBUTES": "k8s.pod.name=web-abc,cloud.account.id=project"},
        ),
        patch("sentry_sdk.scope._global_scope", global_scope),
    ):
        sdk._set_resource_attributes()

    assert global_scope._attributes == {"k8s.pod.name": "web-abc", "cloud.account.id": "project"}


def test_set_resource_attributes_unset_is_noop() -> None:
    global_scope = Scope(ty=sentry_sdk.scope.ScopeType.GLOBAL)
    with (
        patch.dict(os.environ, {"OTEL_RESOURCE_ATTRIBUTES": ""}),
        patch("sentry_sdk.scope._global_scope", global_scope),
    ):
        sdk._set_resource_attributes()

    assert global_scope._attributes == {}


@django_db_all
@override_settings(SENTRY_SDK_CONFIG={"backend_dsn": "https://public@o1.ingest.example.com/1"})
@patch.object(savepoint_overflow, "_overflow_scope", None)
def test_overflow_client_is_built_before_the_main_client() -> None:
    scopes_at_main_init: list[Scope | None] = []

    def record_overflow_scope(**sdk_options: Any) -> None:
        scopes_at_main_init.append(savepoint_overflow._overflow_scope)

    with patch("sentry_sdk.init", side_effect=record_overflow_scope):
        with override_settings(SENTRY_SAVEPOINT_OVERFLOW_DSN="not-a-dsn"):
            sdk.configure_sdk()
        with override_settings(
            SENTRY_SAVEPOINT_OVERFLOW_DSN="https://public@o1.ingest.example.com/2"
        ):
            sdk.configure_sdk()

    [scope_with_bad_dsn, scope_with_good_dsn] = scopes_at_main_init
    assert scope_with_bad_dsn is None
    assert scope_with_good_dsn is not None
    assert scope_with_good_dsn.client.dsn == "https://public@o1.ingest.example.com/2"


class SDKUtilsTest(TestCase):
    def test_context_scope_merge_no_existing_context(self) -> None:
        scope = Scope()
        new_context_data = {"maisey": "silly", "charlie": "goofy"}

        assert "dogs" not in scope._contexts

        merge_context_into_scope("dogs", new_context_data, scope)

        assert "dogs" in scope._contexts
        assert scope._contexts["dogs"] == new_context_data

    def test_context_scope_merge_with_existing_context(self) -> None:
        scope = Scope()
        existing_context_data = {"cory": "nudgy", "bodhi": "floppy"}
        new_context_data = {"maisey": "silly", "charlie": "goofy"}
        scope.set_context("dogs", existing_context_data)

        assert "dogs" in scope._contexts

        merge_context_into_scope("dogs", new_context_data, scope)

        assert scope._contexts["dogs"] == {
            "cory": "nudgy",
            "bodhi": "floppy",
            "maisey": "silly",
            "charlie": "goofy",
        }


@patch("sentry.utils.sdk.logger.warning")
class CheckTagForScopeBleedTest(TestCase):
    def test_no_existing_tag(self, mock_logger_warning: MagicMock) -> None:
        with patch_isolation_scope() as mock_scope:
            mock_scope._tags = {}
            check_tag_for_scope_bleed("org.slug", "squirrel_chasers")

        assert "possible_mistag" not in mock_scope._tags
        assert "scope_bleed.tag.org.slug" not in mock_scope._tags
        assert "scope_bleed" not in mock_scope._contexts
        assert mock_logger_warning.call_count == 0

    def test_matching_existing_tag_single_org(self, mock_logger_warning: MagicMock) -> None:
        with patch_isolation_scope() as mock_scope:
            mock_scope._tags = {"org.slug": "squirrel_chasers"}
            check_tag_for_scope_bleed("org.slug", "squirrel_chasers")

        assert "possible_mistag" not in mock_scope._tags
        assert "scope_bleed.tag.org.slug" not in mock_scope._tags
        assert "scope_bleed" not in mock_scope._contexts
        assert mock_logger_warning.call_count == 0

    def test_matching_existing_tag_multiple_orgs(self, mock_logger_warning: MagicMock) -> None:
        # We don't bother to add the underlying slug list here, since right now it's not checked

        with patch_isolation_scope() as mock_scope:
            mock_scope._tags = {"organization.slug": "[multiple orgs]"}
            check_tag_for_scope_bleed("organization.slug", "[multiple orgs]")

        assert "possible_mistag" not in mock_scope._tags
        assert "scope_bleed.tag.organization.slug" not in mock_scope._tags
        assert "scope_bleed" not in mock_scope._contexts
        assert mock_logger_warning.call_count == 0

    def test_different_existing_tag_single_org(self, mock_logger_warning: MagicMock) -> None:
        with patch_isolation_scope() as mock_scope:
            mock_scope._tags = {"org.slug": "good_dogs"}
            check_tag_for_scope_bleed("org.slug", "squirrel_chasers")

        extra = {
            "previous_org.slug_tag": "good_dogs",
            "new_org.slug_tag": "squirrel_chasers",
        }
        assert "possible_mistag" in mock_scope._tags
        assert "scope_bleed.org.slug" in mock_scope._tags
        assert mock_scope._contexts["scope_bleed"] == extra
        mock_logger_warning.assert_called_with(
            "Tag already set and different (%s).", "org.slug", extra=extra
        )

    def test_different_existing_tag_incoming_is_multiple_orgs(
        self, mock_logger_warning: MagicMock
    ) -> None:
        with patch_isolation_scope() as mock_scope:
            mock_scope._tags = {"organization.slug": "good_dogs"}
            check_tag_for_scope_bleed("organization.slug", "[multiple orgs]")

        extra = {
            "previous_organization.slug_tag": "good_dogs",
            "new_organization.slug_tag": "[multiple orgs]",
        }
        assert "possible_mistag" in mock_scope._tags
        assert "scope_bleed.organization.slug" in mock_scope._tags
        assert mock_scope._contexts["scope_bleed"] == extra
        mock_logger_warning.assert_called_with(
            "Tag already set and different (%s).", "organization.slug", extra=extra
        )

    def test_getting_more_specific_doesnt_count_as_mismatch(
        self, mock_logger_warning: MagicMock
    ) -> None:
        orgs = [self.create_organization() for _ in range(3)]

        with patch_isolation_scope() as mock_scope:
            mock_scope.set_tag("organization.slug", "[multiple orgs]")
            mock_scope.set_tag("organization", "[multiple orgs]")
            mock_scope.set_context(
                "organization", {"multiple possible": [org.slug for org in orgs]}
            )
            check_tag_for_scope_bleed("organization.slug", orgs[1].slug)

        assert "possible_mistag" not in mock_scope._tags
        assert "scope_bleed.tag.organization.slug" not in mock_scope._tags
        assert "scope_bleed" not in mock_scope._contexts
        assert mock_logger_warning.call_count == 0

    def test_overwriting_list_with_non_member_single_org_counts_as_mismatch(
        self, mock_logger_warning: MagicMock
    ) -> None:
        orgs = [self.create_organization() for _ in range(3)]

        with patch_isolation_scope() as mock_scope:
            mock_scope.set_tag("organization.slug", "[multiple orgs]")
            mock_scope.set_tag("organization", "[multiple orgs]")
            mock_scope.set_context(
                "organization", {"multiple possible": [org.slug for org in orgs]}
            )
            check_tag_for_scope_bleed("organization.slug", "squirrel_chasers")

        extra = {
            "previous_organization.slug_tag": "[multiple orgs]",
            "new_organization.slug_tag": "squirrel_chasers",
        }
        assert "possible_mistag" in mock_scope._tags
        assert "scope_bleed.organization.slug" in mock_scope._tags
        assert mock_scope._contexts["scope_bleed"] == extra
        mock_logger_warning.assert_called_with(
            "Tag already set and different (%s).", "organization.slug", extra=extra
        )

    def test_add_to_scope_being_false(self, mock_logger_warning: MagicMock) -> None:
        with patch_isolation_scope() as mock_scope:
            mock_scope._tags = {"org.slug": "good_dogs"}
            check_tag_for_scope_bleed("org.slug", "squirrel_chasers", add_to_scope=False)

        extra = {
            "previous_org.slug_tag": "good_dogs",
            "new_org.slug_tag": "squirrel_chasers",
        }

        # no data added to scope, even though there's a mismatch
        assert "possible_mistag" not in mock_scope._tags
        assert "scope_bleed.tag.org.slug" not in mock_scope._tags
        assert "scope_bleed" not in mock_scope._contexts
        mock_logger_warning.assert_called_with(
            "Tag already set and different (%s).", "org.slug", extra=extra
        )

    def test_string_vs_int(self, mock_logger_warning: MagicMock) -> None:
        with patch_isolation_scope() as mock_scope:
            mock_scope._tags = {"org.id": "12311121"}
            check_tag_for_scope_bleed("org.id", 12311121)

        assert "possible_mistag" not in mock_scope._tags
        assert "scope_bleed.tag.org.id" not in mock_scope._tags
        assert "scope_bleed" not in mock_scope._contexts
        assert mock_logger_warning.call_count == 0

    def test_int_vs_string(self, mock_logger_warning: MagicMock) -> None:
        with patch_isolation_scope() as mock_scope:
            mock_scope._tags = {"org.id": 12311121}
            check_tag_for_scope_bleed("org.id", "12311121")

        assert "possible_mistag" not in mock_scope._tags
        assert "scope_bleed.tag.org.id" not in mock_scope._tags
        assert "scope_bleed" not in mock_scope._contexts
        assert mock_logger_warning.call_count == 0


class CheckScopeTransactionTest(TestCase):
    @patch("sentry.utils.sdk.LEGACY_RESOLVER.resolve", return_value="/dogs/{name}/")
    def test_scope_has_correct_transaction(self, mock_resolve: MagicMock) -> None:
        mock_scope = Scope()
        mock_scope._transaction = "/dogs/{name}/"

        with patch("sentry.utils.sdk.sentry_sdk.get_current_scope", return_value=mock_scope):
            mismatch = check_current_scope_transaction(Request(HttpRequest()))
            assert mismatch is None

    @patch("sentry.utils.sdk.LEGACY_RESOLVER.resolve", return_value="/dogs/{name}/")
    def test_scope_has_wrong_transaction(self, mock_resolve: MagicMock) -> None:
        mock_scope = Scope()
        mock_scope._transaction = "/tricks/{trick_name}/"

        with patch("sentry.utils.sdk.sentry_sdk.get_current_scope", return_value=mock_scope):
            mismatch = check_current_scope_transaction(Request(HttpRequest()))
            assert mismatch == {
                "scope_transaction": "/tricks/{trick_name}/",
                "request_transaction": "/dogs/{name}/",
            }

    @patch("sentry.utils.sdk.LEGACY_RESOLVER.resolve", return_value="/dogs/{name}/")
    def test_custom_transaction_name(self, mock_resolve: MagicMock) -> None:
        mock_scope = Scope()
        mock_scope._transaction = "/tricks/{trick_name}/"
        mock_scope._transaction_info["source"] = "custom"

        with patch("sentry.utils.sdk.sentry_sdk.get_current_scope", return_value=mock_scope):
            mismatch = check_current_scope_transaction(Request(HttpRequest()))
            # custom transaction names shouldn't be flagged even if they don't match
            assert mismatch is None


@patch("sentry_sdk.capture_exception")
class CaptureExceptionWithScopeCheckTest(TestCase):
    def test_passes_along_exception(self, mock_sdk_capture_exception: MagicMock) -> None:
        err = Exception()

        with patch("sentry.utils.sdk.check_current_scope_transaction", return_value=None):
            capture_exception_with_scope_check(err)

        assert mock_sdk_capture_exception.call_args.args[0] == err

    @patch("sentry.utils.sdk.check_current_scope_transaction")
    def test_doesnt_check_transaction_if_no_request(
        self,
        mock_check_transaction: MagicMock,
        mock_sdk_capture_exception: MagicMock,
    ) -> None:
        capture_exception_with_scope_check(Exception())

        assert mock_check_transaction.call_count == 0

    def test_no_transaction_mismatch(self, mock_sdk_capture_exception: MagicMock) -> None:
        with patch("sentry.utils.sdk.check_current_scope_transaction", return_value=None):
            capture_exception_with_scope_check(Exception(), request=Request(HttpRequest()))

        passed_scope = mock_sdk_capture_exception.call_args.kwargs["scope"]

        assert isinstance(passed_scope, Scope)
        assert "scope_bleed.transaction" not in passed_scope._tags
        assert "scope_bleed" not in passed_scope._contexts

    def test_with_transaction_mismatch(self, mock_sdk_capture_exception: MagicMock) -> None:
        scope_bleed_data = {
            "scope_transaction": "/tricks/{trick_name}/",
            "request_transaction": "/dogs/{name}/",
        }

        with patch(
            "sentry.utils.sdk.check_current_scope_transaction", return_value=scope_bleed_data
        ):
            capture_exception_with_scope_check(Exception(), request=Request(HttpRequest()))

        passed_scope = mock_sdk_capture_exception.call_args.kwargs["scope"]

        assert isinstance(passed_scope, Scope)
        assert passed_scope._tags["scope_bleed.transaction"] is True
        assert passed_scope._contexts["scope_bleed"] == scope_bleed_data

    def test_no_scope_data_passed(self, mock_sdk_capture_exception: MagicMock) -> None:
        capture_exception_with_scope_check(Exception())

        passed_scope = mock_sdk_capture_exception.call_args.kwargs["scope"]
        empty_scope = Scope(client=passed_scope.client)

        for entry in empty_scope.__slots__:
            # _propagation_context is generated on __init__ for tracing without performance
            # so is different every time. Same with client in SDK >=2.0.
            if entry in ("_propagation_context", "client"):
                continue
            # No new scope data should be passed
            assert getattr(passed_scope, entry) == getattr(empty_scope, entry)

    def test_passes_along_incoming_scope_object(
        self, mock_sdk_capture_exception: MagicMock
    ) -> None:
        incoming_scope_arg = Scope()

        capture_exception_with_scope_check(Exception(), scope=incoming_scope_arg)

        passed_scope = mock_sdk_capture_exception.call_args.kwargs["scope"]

        assert passed_scope == incoming_scope_arg

    def test_merges_incoming_scope_obj_and_args(
        self, mock_sdk_capture_exception: MagicMock
    ) -> None:
        incoming_scope_arg = Scope()
        incoming_scope_arg.set_level("info")

        capture_exception_with_scope_check(
            Exception(), scope=incoming_scope_arg, fingerprint="pawprint"
        )

        passed_scope = mock_sdk_capture_exception.call_args.kwargs["scope"]

        assert passed_scope._level == "info"
        assert passed_scope._fingerprint == "pawprint"

    def test_passes_along_incoming_scope_args(self, mock_sdk_capture_exception: MagicMock) -> None:
        capture_exception_with_scope_check(Exception(), fingerprint="pawprint")

        passed_scope = mock_sdk_capture_exception.call_args.kwargs["scope"]

        assert passed_scope._fingerprint == "pawprint"

    def test_doesnt_overwrite_incoming_scope_bleed_context(
        self, mock_sdk_capture_exception: MagicMock
    ) -> None:
        existing_scope_bleed_data = {
            "previous_org.slug_tag": "good_dogs",
            "new_org.slug_tag": "squirrel_chasers",
        }
        transaction_scope_bleed_data = {
            "scope_transaction": "/tricks/{trick_name}/",
            "request_transaction": "/dogs/{name}/",
        }
        incoming_scope_arg = Scope()
        incoming_scope_arg.set_context("scope_bleed", existing_scope_bleed_data)

        with patch(
            "sentry.utils.sdk.check_current_scope_transaction",
            return_value=transaction_scope_bleed_data,
        ):
            capture_exception_with_scope_check(
                Exception(), request=Request(HttpRequest()), scope=incoming_scope_arg
            )

        passed_scope = mock_sdk_capture_exception.call_args.kwargs["scope"]

        # both old and new data should be included
        assert "previous_org.slug_tag" in passed_scope._contexts["scope_bleed"]
        assert "new_org.slug_tag" in passed_scope._contexts["scope_bleed"]
        assert "scope_transaction" in passed_scope._contexts["scope_bleed"]
        assert "request_transaction" in passed_scope._contexts["scope_bleed"]


class BindOrganizationContextTest(TestCase):
    def setUp(self) -> None:
        self.org = self.create_organization()

    def test_simple(self) -> None:
        with patch_isolation_scope() as mock_scope:
            bind_organization_context(self.org)

            assert mock_scope._tags == {
                "organization": self.org.id,
                "organization.slug": self.org.slug,
            }
            assert mock_scope._contexts == {
                "organization": {
                    "id": self.org.id,
                    "slug": self.org.slug,
                }
            }

    def test_adds_values_from_context_helper(self) -> None:
        mock_context_helper = MagicMock(
            wraps=lambda scope, organization: scope.set_tag("organization.name", organization.name)
        )

        with patch_isolation_scope() as mock_scope:
            with patch.object(settings, "SENTRY_ORGANIZATION_CONTEXT_HELPER", mock_context_helper):
                bind_organization_context(self.org)

                assert mock_context_helper.call_count == 1
                assert mock_scope._tags == {
                    "organization": self.org.id,
                    "organization.slug": self.org.slug,
                    "organization.name": self.org.name,
                }

    def test_handles_context_helper_error(self) -> None:
        mock_context_helper = MagicMock(side_effect=Exception)

        with patch_isolation_scope() as mock_scope:
            with patch.object(settings, "SENTRY_ORGANIZATION_CONTEXT_HELPER", mock_context_helper):
                bind_organization_context(self.org)

                assert mock_context_helper.call_count == 1
                assert mock_scope._tags == {
                    "organization": self.org.id,
                    "organization.slug": self.org.slug,
                }


class BindAmbiguousOrgContextTest(TestCase):
    def _make_orgs(self, n: int) -> list[Organization]:
        return [self.create_organization() for _ in range(n)]

    def test_simple(self) -> None:
        orgs = self._make_orgs(3)

        with patch_isolation_scope() as mock_scope:
            bind_ambiguous_org_context(orgs, "integration id=1231")

            assert mock_scope._tags == {
                "organization": "[multiple orgs]",
                "organization.slug": "[multiple orgs]",
            }
            assert mock_scope._contexts == {
                "organization": {
                    "multiple possible": [org.slug for org in orgs],
                    "source": "integration id=1231",
                },
            }

    def test_doesnt_overwrite_org_in_list(self) -> None:
        orgs = self._make_orgs(3)
        single_org = orgs[2]
        expected_tags = {
            "organization": single_org.id,
            "organization.slug": single_org.slug,
        }
        expected_contexts = {
            "organization": {
                "id": single_org.id,
                "slug": single_org.slug,
            }
        }

        with patch_isolation_scope() as mock_scope:
            # First add data from a single org in our list
            bind_organization_context(single_org)

            assert mock_scope._tags == expected_tags
            assert mock_scope._contexts == expected_contexts

            # Now try to overwrite that with the whole list, which should be a no-op
            bind_ambiguous_org_context(orgs, "integration id=1231")

            assert mock_scope._tags == expected_tags
            assert mock_scope._contexts == expected_contexts

    def test_does_overwrite_org_not_in_list(self) -> None:
        other_org, *orgs = self._make_orgs(4)
        assert other_org.slug not in [org.slug for org in orgs]

        with patch_isolation_scope() as mock_scope:
            # First add data from a single org not in our list
            bind_organization_context(other_org)

            assert mock_scope._tags == {
                "organization": other_org.id,
                "organization.slug": other_org.slug,
            }

            # Now try to overwrite that with the whole list, which should work
            bind_ambiguous_org_context(orgs, "integration id=1231")

            assert mock_scope._tags == {
                "organization": "[multiple orgs]",
                "organization.slug": "[multiple orgs]",
                "possible_mistag": True,
                "scope_bleed.organization.slug": True,
            }
            assert mock_scope._contexts == {
                "organization": {
                    "multiple possible": [org.slug for org in orgs],
                    "source": "integration id=1231",
                },
                "scope_bleed": {
                    "previous_organization.slug_tag": other_org.slug,
                    "new_organization.slug_tag": "[multiple orgs]",
                },
            }

    def test_truncates_list(self) -> None:
        orgs = self._make_orgs(5)

        with patch.object(sdk, "_AMBIGUOUS_ORG_CUTOFF", 3), patch_isolation_scope() as mock_scope:
            bind_ambiguous_org_context(orgs, "integration id=1231")

            slug_list_in_org_context = mock_scope._contexts["organization"]["multiple possible"]
            assert len(slug_list_in_org_context) == 3
            assert slug_list_in_org_context[-1] == "... (3 more)"


class SDKLoggerTest(TestCase):
    def test_flatten_dict(self) -> None:
        class Dog:
            def __init__(self, name: str) -> None:
                self.name = name

            def __str__(self) -> str:
                return f"<Dog('{self.name}')>"

        nested_dict = {
            "aardvark": {
                "bobcat": "chipmunk",
                "dingo": {
                    "elephant": "fox",
                    "giraffe": [
                        "hippo",
                        "iguana",
                    ],
                },
            },
            "jackrabbit": [
                "kangaroo",
                {
                    "lemur": "manatee",
                    "narwhal": [
                        {
                            "otter": "porcupine",
                        },
                    ],
                },
            ],
            "quokka": {},
            "raccoon": [],
            "squirrel": tuple(),
            "tiger": set(),
            "uakari": "",
            "vaquita": "None",
            "wolf": 11,
            "xerus": 2.1,
            "yak": True,
            "zebra": Dog("maisey"),
        }

        assert sdk_logger.flatten_dict(nested_dict) == {
            "aardvark.bobcat": "chipmunk",
            "aardvark.dingo.elephant": "fox",
            "aardvark.dingo.giraffe.0": "hippo",
            "aardvark.dingo.giraffe.1": "iguana",
            "jackrabbit.0": "kangaroo",
            "jackrabbit.1.lemur": "manatee",
            "jackrabbit.1.narwhal.0.otter": "porcupine",
            "quokka": "{}",
            "raccoon": "[]",
            "squirrel": "()",
            "tiger": "set()",
            "uakari": '""',
            "vaquita": "None",
            "wolf": 11,
            "xerus": 2.1,
            "yak": True,
            "zebra": "<Dog('maisey')>",
        }

    def test_flatten_dict_obeys_max_depth(self) -> None:
        very_deep_dict = {
            "armadillo": "baboon",
            "coati": {
                "dolphin": "elk",
            },
            "flamingo": {
                "gorilla": {
                    "hamster": "ibex",
                }
            },
            "jaguar": {
                "koala": {
                    "loon": {
                        "mongoose": "newt",
                    }
                }
            },
            "okapi": {
                "panther": {
                    "quail": {
                        "rattlesnake": {
                            "starfish": "tapir",
                        }
                    }
                }
            },
            "unau": {
                "vole": {
                    "wombat": {
                        "xeme": {
                            "yabby": {
                                "zokor": "anzu",
                            }
                        }
                    }
                }
            },
            "banshee": {
                "chupacabra": {
                    "dragon": {
                        "elf": {
                            "faun": {
                                "gryphon": {
                                    "hydra": "ipotane",
                                }
                            }
                        }
                    }
                }
            },
            "jackalope": {
                "kraken": {
                    "longma": {
                        "manticore": {
                            "naga": {
                                "ogre": {
                                    "pegasus": {
                                        "quetzalcoatl": "roc",
                                    }
                                }
                            }
                        }
                    }
                }
            },
            "sphinx": {
                "troll": {
                    "unicorn": {
                        "valkyrie": {
                            "wolpertinger": {
                                "xiao": {
                                    "yeti": {
                                        "zombie": {
                                            "amphiptere": "buraq",
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            },
        }

        assert sdk_logger.flatten_dict(very_deep_dict) == {
            "armadillo": "baboon",
            "coati.dolphin": "elk",
            "flamingo.gorilla.hamster": "ibex",
            "jaguar.koala.loon.mongoose": "newt",
            "okapi.panther.quail.rattlesnake.starfish": "tapir",
            "unau.vole.wombat.xeme.yabby.zokor": "anzu",
            "banshee.chupacabra.dragon.elf.faun.gryphon": '{"hydra":"ipotane"}',
            "jackalope.kraken.longma.manticore.naga.ogre": '{"pegasus":{"quetzalcoatl":"roc"}}',
            "sphinx.troll.unicorn.valkyrie.wolpertinger.xiao": '{"yeti":{"zombie":{"amphiptere":"buraq"}}}',
        }

        assert sdk_logger.flatten_dict(very_deep_dict, max_depth=3) == {
            "armadillo": "baboon",
            "coati.dolphin": "elk",
            "flamingo.gorilla.hamster": "ibex",
            "jaguar.koala.loon": '{"mongoose":"newt"}',
            "okapi.panther.quail": '{"rattlesnake":{"starfish":"tapir"}}',
            "unau.vole.wombat": '{"xeme":{"yabby":{"zokor":"anzu"}}}',
            "banshee.chupacabra.dragon": '{"elf":{"faun":{"gryphon":{"hydra":"ipotane"}}}}',
            "jackalope.kraken.longma": '{"manticore":{"naga":{"ogre":{"pegasus":{"quetzalcoatl":"roc"}}}}}',
            "sphinx.troll.unicorn": '{"valkyrie":{"wolpertinger":{"xiao":{"yeti":{"zombie":{"amphiptere":"buraq"}}}}}}',
        }

        assert sdk_logger.flatten_dict(very_deep_dict, max_depth=10) == {
            "armadillo": "baboon",
            "coati.dolphin": "elk",
            "flamingo.gorilla.hamster": "ibex",
            "jaguar.koala.loon.mongoose": "newt",
            "okapi.panther.quail.rattlesnake.starfish": "tapir",
            "unau.vole.wombat.xeme.yabby.zokor": "anzu",
            "banshee.chupacabra.dragon.elf.faun.gryphon.hydra": "ipotane",
            "jackalope.kraken.longma.manticore.naga.ogre.pegasus.quetzalcoatl": "roc",
            "sphinx.troll.unicorn.valkyrie.wolpertinger.xiao.yeti.zombie.amphiptere": "buraq",
        }

    @patch("sentry_sdk.logger.info")
    def test_flattens_attributes(self, mock_sdk_logger_info: MagicMock) -> None:
        sdk_logger.info("dogs are great", attributes={"adopt": ["don't", "shop"]})
        mock_sdk_logger_info.assert_called_with(
            "dogs are great", attributes={"adopt.0": "don't", "adopt.1": "shop"}
        )

    @patch("sentry_sdk.logger.info")
    def test_passes_kwargs_to_sdk_function(self, mock_sdk_logger_info: MagicMock) -> None:
        sdk_logger.info("{animal} are {adj}", animal="dogs", adj="great")
        mock_sdk_logger_info.assert_called_with("{animal} are {adj}", animal="dogs", adj="great")

    @patch("sentry_sdk.logger.info")
    @patch("sentry.utils.sdk.sdk_logger.flatten_dict", wraps=sdk_logger.flatten_dict)
    def test_passes_max_depth_to_flatten_method_but_not_sdk_function(
        self, mock_flatten_dict: MagicMock, mock_sdk_logger_info: MagicMock
    ) -> None:
        sdk_logger.info(
            "{animal} are {adj}",
            animal="dogs",
            adj="great",
            attributes={"adopt": "don't shop"},
            max_attribute_depth=3,
        )

        mock_flatten_dict.assert_called_with({"adopt": "don't shop"}, max_depth=3)
        mock_sdk_logger_info.assert_called_with(
            "{animal} are {adj}", animal="dogs", adj="great", attributes={"adopt": "don't shop"}
        )

    @patch("sentry_sdk.logger.trace")
    def test_calls_sdk_trace_function(self, mock_sdk_logger_trace: MagicMock) -> None:
        sdk_logger.trace("dogs are great")
        mock_sdk_logger_trace.assert_called_with("dogs are great")

    @patch("sentry_sdk.logger.debug")
    def test_calls_sdk_debug_function(self, mock_sdk_logger_debug: MagicMock) -> None:
        sdk_logger.debug("dogs are great")
        mock_sdk_logger_debug.assert_called_with("dogs are great")

    @patch("sentry_sdk.logger.info")
    def test_calls_sdk_info_function(self, mock_sdk_logger_info: MagicMock) -> None:
        sdk_logger.info("dogs are great")
        mock_sdk_logger_info.assert_called_with("dogs are great")

    @patch("sentry_sdk.logger.warning")
    def test_calls_sdk_warning_function(self, mock_sdk_logger_warning: MagicMock) -> None:
        sdk_logger.warning("dogs are great")
        mock_sdk_logger_warning.assert_called_with("dogs are great")

    @patch("sentry_sdk.logger.error")
    def test_calls_sdk_error_function(self, mock_sdk_logger_error: MagicMock) -> None:
        sdk_logger.error("dogs are great")
        mock_sdk_logger_error.assert_called_with("dogs are great")

    @patch("sentry_sdk.logger.fatal")
    def test_calls_sdk_fatal_function(self, mock_sdk_logger_fatal: MagicMock) -> None:
        sdk_logger.fatal("dogs are great")
        mock_sdk_logger_fatal.assert_called_with("dogs are great")


def test_before_send_error_level() -> None:
    event = {
        "tags": {
            "silo_mode": "REGION",
            "sentry_region": "testregion456576",
        },
        "level": "error",
    }
    hint = {"exc_info": (OperationalError, OperationalError("test"), None)}
    event_with_before_send = sdk.before_send(event, hint)  # type: ignore[arg-type]
    assert event_with_before_send
    assert event_with_before_send["level"] == "warning"


def test_before_send_adds_tags_when_event_has_none() -> None:
    event = sdk.before_send({"level": "error"}, {})
    assert event
    assert event["tags"] == {
        "silo_mode": str(settings.SILO_MODE),
        "sentry_region": settings.SENTRY_LOCAL_CELL,
    }


def test_before_send_preserves_existing_tags() -> None:
    event = sdk.before_send({"level": "error", "tags": {"foo": "bar"}}, {})
    assert event
    assert event["tags"] == {
        "foo": "bar",
        "silo_mode": str(settings.SILO_MODE),
        "sentry_region": settings.SENTRY_LOCAL_CELL,
    }


SETUP_QUERY = "code=oauth-code&state=csrf-state&setup_action=install"
FILTERED_SETUP_QUERY = "code=%5BFiltered%5D&state=%5BFiltered%5D&setup_action=install"


def test_before_send_filters_setup_callback() -> None:
    event: Event = {
        "request": {
            "url": "https://sentry.io/extensions/github/setup/",
            "query_string": "code=a%2Fb%2Bsecret&c%6fde=second-code&state=csrf-state&id=1",
        },
        "exception": {
            "values": [
                {
                    "value": "failed with csrf-state",
                    "stacktrace": {
                        "frames": [
                            {
                                "vars": {
                                    "codes": ["a/b+secret", "second-code"],
                                    "environ": {"HTTP_COOKIE": "sentrysid=session"},
                                }
                            }
                        ]
                    },
                }
            ]
        },
        "breadcrumbs": {
            "values": [{"data": {"url": "/extensions/github/setup/?code=a%2Fb%2Bsecret"}}]
        },
    }
    filtered = sdk.before_send(event, {})
    assert filtered
    for secret in ("a/b+secret", "a%2Fb%2Bsecret", "second-code", "csrf-state", "sentrysid"):
        assert secret not in repr(filtered)
    assert str(filtered["request"]["query_string"]).endswith("&id=1")
    assert "failed with [Filtered]" in repr(filtered)


def test_before_send_filters_submitted_passwords() -> None:
    password = "it's a\\secret"
    event: Event = {
        "request": {
            "url": "https://sentry.io/api/0/users/me/password/",
            "data": {"passwordNew": password, "password": "short", "name": "Jane"},
        },
        "exception": {
            "values": [
                {
                    "value": f"failed with {password}",
                    "stacktrace": {
                        "frames": [
                            {
                                "vars": {
                                    "value": repr(password),
                                    "serializer": f"Serializer(data={{'passwordNew': {password!r}}})",
                                    "attempt": "1",
                                }
                            }
                        ]
                    },
                }
            ]
        },
    }
    filtered = sdk.before_send(event, {})
    assert filtered
    assert filtered["request"]["data"] == {
        "passwordNew": "[Filtered]",
        "password": "[Filtered]",
        "name": "Jane",
    }
    exception = filtered["exception"]["values"][0]
    assert exception["value"] == "failed with [Filtered]"
    frame_vars = exception["stacktrace"]["frames"][0]["vars"]
    assert "secret" not in repr(frame_vars)
    assert frame_vars["attempt"] == "1"


@pytest.mark.parametrize("data", [None, "password=a-long-password", ["password"], {"name": "Jane"}])
def test_before_send_keeps_bodies_without_passwords(data: object) -> None:
    event = sdk.before_send({"request": {"data": data}, "message": "failed"}, {})
    assert event
    assert event["request"]["data"] == data
    assert event["message"] == "failed"


def test_before_send_keeps_code_and_state_elsewhere() -> None:
    request = {"url": "https://sentry.io/settings/", "query_string": SETUP_QUERY}
    event = sdk.before_send({"request": dict(request), "message": "csrf-state"}, {})
    assert event
    assert event["request"] == request
    assert event["message"] == "csrf-state"


@pytest.mark.parametrize("host", ["[x", "a]", "[::1x]"])
def test_before_send_keeps_events_with_malformed_hosts(host: str) -> None:
    event = sdk.before_send(
        {
            "request": {
                "url": f"http://{host}/extensions/github/setup/",
                "query_string": SETUP_QUERY,
            },
            "message": "csrf-state",
        },
        {},
    )
    assert event
    assert event["request"]["query_string"] == FILTERED_SETUP_QUERY
    assert event["message"] == "[Filtered]"


def test_before_send_filters_setup_callback_referer() -> None:
    event = sdk.before_send(
        {
            "request": {
                "url": "https://sentry.io/settings/",
                "headers": {"Referer": f"https://sentry.io/extensions/github/setup/?{SETUP_QUERY}"},
            },
        },
        {},
    )
    assert event
    assert event["request"]["headers"] == {
        "Referer": f"https://sentry.io/extensions/github/setup/?{FILTERED_SETUP_QUERY}"
    }


@patch("sentry.utils.sdk._filter_setup_callback_event", side_effect=ValueError)
def test_before_send_drops_request_when_filtering_fails(mock_filter: MagicMock) -> None:
    event = sdk.before_send(
        {"request": {"url": "https://sentry.io/", "query_string": SETUP_QUERY}, "message": "m"},
        {},
    )
    assert event
    assert "request" not in event
    assert event["message"] == "m"


def test_before_send_does_not_search_for_short_values() -> None:
    event = sdk.before_send(
        {
            "request": {
                "url": "https://sentry.io/extensions/github/setup/",
                "query_string": "state=a",
            },
            "message": "a banana",
        },
        {},
    )
    assert event
    assert event["request"]["query_string"] == "state=%5BFiltered%5D"
    assert event["message"] == "a banana"


def make_request_span(path: str, *, is_segment: bool = True) -> SpanJSON:
    return {
        "trace_id": "a" * 32,
        "span_id": "b" * 16,
        "name": "request",
        "status": "ok",
        "is_segment": is_segment,
        "start_timestamp": 0.0,
        "attributes": {
            "url.path": path,
            "http.query": SETUP_QUERY,
            "url.full": f"https://sentry.io{path}?{SETUP_QUERY}",
        },
    }


@pytest.mark.parametrize("provider", ["github", "gitlab"])
def test_before_send_span_filters_setup_callback(provider: str) -> None:
    path = f"/extensions/{provider}/setup/"
    span = sdk.before_send_span(make_request_span(path), {})
    assert span
    assert span["attributes"] == {
        "url.path": path,
        "http.query": FILTERED_SETUP_QUERY,
        "url.full": f"https://sentry.io{path}?{FILTERED_SETUP_QUERY}",
    }


def test_before_send_span_filters_setup_callback_referer() -> None:
    span = make_request_span("/settings/")
    span["attributes"]["http.request.header.referer"] = [
        f"https://sentry.io/extensions/github/setup/?{SETUP_QUERY}"
    ]
    filtered = sdk.before_send_span(span, {})
    assert filtered
    assert filtered["attributes"]["http.request.header.referer"] == [
        f"https://sentry.io/extensions/github/setup/?{FILTERED_SETUP_QUERY}"
    ]


def test_before_send_span_keeps_other_spans() -> None:
    span = make_request_span("/settings/")
    assert sdk.before_send_span(span, {}) == make_request_span("/settings/")
    child = make_request_span("/extensions/github/setup/", is_segment=False)
    assert sdk.before_send_span(child, {}) is child


@patch("sentry.utils.sdk.in_random_rollout", return_value=True)
def test_before_send_log_filters_setup_callback(mock_in_rollout: MagicMock) -> None:
    url = "https://sentry.io/extensions/github/setup/?"
    log = cast(
        Log,
        {
            "body": f"request to {url}{SETUP_QUERY} done",
            "attributes": {"url": url + SETUP_QUERY, "other": "state=kept", "count": 1},
        },
    )
    filtered = sdk.before_send_log(log, {})
    assert filtered
    assert filtered["body"] == f"request to {url}{FILTERED_SETUP_QUERY} done"
    assert filtered["attributes"] == {
        "url": url + FILTERED_SETUP_QUERY,
        "other": "state=kept",
        "count": 1,
    }


@patch("sentry.utils.sdk.in_random_rollout", return_value=True)
def test_before_send_log_filters_setup_callback_in_objects(mock_in_rollout: MagicMock) -> None:
    path = "/extensions/github/setup/"
    request = RequestFactory().get(f"{path}?{SETUP_QUERY}")
    other_request = RequestFactory().get("/settings/?code=kept")
    log = cast(
        Log,
        {
            "body": "Internal Server Error",
            "attributes": {
                "request": request,
                "drf_request": Request(request),
                "typed": {"type": "string", "value": f"{path}?{SETUP_QUERY}"},
                "urls": [f"{path}?{SETUP_QUERY}"],
                "other_request": other_request,
                "other_urls": ["/settings/"],
            },
        },
    )
    filtered = sdk.before_send_log(log, {})
    assert filtered
    attributes: dict[str, Any] = filtered["attributes"]
    assert attributes["request"] == f"<WSGIRequest: GET '{path}?{FILTERED_SETUP_QUERY}'>"
    for key in ("drf_request", "typed", "urls"):
        assert FILTERED_SETUP_QUERY in str(attributes[key])
        assert "oauth-code" not in repr(attributes[key])
        assert "csrf-state" not in repr(attributes[key])
    assert attributes["other_request"] is other_request
    assert attributes["other_urls"] == ["/settings/"]
