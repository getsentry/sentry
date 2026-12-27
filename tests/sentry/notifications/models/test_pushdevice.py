from sentry.testutils.cases import TestCase
from sentry.testutils.silo import control_silo_test


@control_silo_test
class PushDeviceTest(TestCase):
    def test_repr_omits_token(self) -> None:
        device = self.create_push_device(token="abc123")

        assert "abc123" not in repr(device)
