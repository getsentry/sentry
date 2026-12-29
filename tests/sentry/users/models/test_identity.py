from sentry.hybridcloud.models.outbox import ControlOutbox
from sentry.hybridcloud.outbox.category import OutboxCategory, OutboxScope
from sentry.identity import register
from sentry.identity.providers.dummy import DummyProvider
from sentry.models.tombstone import CellTombstone
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test, create_test_cells
from sentry.types.cell import find_all_cell_names
from sentry.users.models.identity import Identity


@control_silo_test(cells=create_test_cells("us", "de"))
class IdentityTestCase(TestCase):
    def test_get_provider(self) -> None:
        integration = self.create_integration(
            organization=self.organization, provider="dummy", external_id="tester_id"
        )
        provider_model = self.create_identity_provider(integration=integration)
        register(DummyProvider)
        identity_model = self.create_identity(
            user=self.user, identity_provider=provider_model, external_id="identity_id"
        )

        provider = identity_model.get_provider()
        assert provider.name == "Dummy"
        assert provider.key == "dummy"

    def test_delete_does_not_drain_outboxes_inline(self) -> None:
        integration = self.create_integration(
            organization=self.organization, provider="dummy", external_id="tester_id"
        )
        provider_model = self.create_identity_provider(integration=integration)
        identity = self.create_identity(
            user=self.user, identity_provider=provider_model, external_id="identity_id"
        )
        identity_id = identity.id
        ControlOutbox.objects.filter(shard_identifier=self.user.id).delete()

        identity.delete()

        outboxes = ControlOutbox.objects.filter(
            shard_scope=OutboxScope.USER_SCOPE,
            shard_identifier=self.user.id,
            category=OutboxCategory.IDENTITY_UPDATE,
        )
        assert {o.cell_name for o in outboxes} == set(find_all_cell_names())

        with outbox_runner():
            pass

        assert not outboxes.all().exists()
        with assume_test_silo_mode(SiloMode.CELL):
            assert CellTombstone.objects.filter(
                table_name=Identity._meta.db_table, object_identifier=identity_id
            ).exists()
