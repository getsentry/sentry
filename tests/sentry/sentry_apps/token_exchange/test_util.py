from sentry.sentry_apps.token_exchange.util import internal_integration_token_exchange_blocked
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import control_silo_test

OPTION = "sentry-apps.block-internal-integration-token-exchange"


@control_silo_test
class InternalIntegrationTokenExchangeBlockedTest(TestCase):
    def test_external_app_is_never_blocked(self) -> None:
        app = self.create_sentry_app(organization=self.organization)
        with override_options({OPTION: True}):
            assert internal_integration_token_exchange_blocked(app, "refresh_token") is False

    def test_missing_app_is_never_blocked(self) -> None:
        with override_options({OPTION: True}):
            assert internal_integration_token_exchange_blocked(None, "refresh_token") is False

    def test_internal_app_follows_the_killswitch(self) -> None:
        app = self.create_internal_integration(organization=self.organization)
        with override_options({OPTION: False}):
            assert internal_integration_token_exchange_blocked(app, "refresh_token") is False
        with override_options({OPTION: True}):
            assert internal_integration_token_exchange_blocked(app, "refresh_token") is True
