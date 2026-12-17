from datetime import date
import importlib
from types import SimpleNamespace

from django.db import connections, router
from django.db.migrations.state import StateApps

from sentry.silo.safety import unguarded_write
from sentry.testutils.cases import TestMigrations
from sentry.testutils.silo import control_silo_test

# A leading digit is legal in a module name but not in a dotted import path.
migration = importlib.import_module(
    "sentry.service_accounts.migrations.0010_backfill_serviceaccount_public_user_id"
)


@control_silo_test
class BackfillServiceAccountPublicUserIdTest(TestMigrations):
    app = "service_accounts"
    # The accounts and the user id sequence live in the control database.
    connection = "control"
    run_until = date(2026, 12, 30)
    migrate_from = "0009_add_serviceaccount_public_user_id"
    migrate_to = "0010_backfill_serviceaccount_public_user_id"

    def setup_before_migration(self, apps: StateApps) -> None:
        ServiceAccount = apps.get_model("service_accounts", "ServiceAccount")
        User = apps.get_model("sentry", "User")
        self.user_ids = [User.objects.create(username=f"user-{i}").id for i in range(3)]

        def create(name: str, organization_id: int = 1, **kwargs: object) -> int:
            # Historical models write no outboxes, and replicas don't matter here.
            with unguarded_write(using=router.db_for_write(ServiceAccount)):
                return ServiceAccount.objects.create(
                    organization_id=organization_id, name=name, **kwargs
                ).id

        self.missing = [create("first"), create("second"), create("deleted", is_active=False)]
        self.kept_id = 10**12
        self.kept = create("already-set", public_user_id=self.kept_id)
        self.other_org = create("first", organization_id=2)
        self.missing.append(self.other_org)

    def test_backfill(self) -> None:
        ServiceAccount = self.apps.get_model("service_accounts", "ServiceAccount")
        User = self.apps.get_model("sentry", "User")
        public_ids = dict(ServiceAccount.objects.values_list("id", "public_user_id"))

        with self.subTest("every account without an id gets its own"):
            backfilled = [public_ids[account_id] for account_id in self.missing]
            assert None not in backfilled
            assert len(set(backfilled)) == len(backfilled)

        with self.subTest("ids come after the users that existed"):
            assert min(backfilled) > max(self.user_ids)
            assert not User.objects.filter(id__in=backfilled).exists()

        with self.subTest("an account that already had an id keeps it"):
            assert public_ids[self.kept] == self.kept_id

        with self.subTest("users created afterwards never get a backfilled id"):
            assert User.objects.create(username="later").id > max(backfilled)

        with self.subTest("running it again changes nothing"):
            schema_editor = SimpleNamespace(connection=connections[self.connection])
            migration.backfill_public_user_id(self.apps, schema_editor)
            assert dict(ServiceAccount.objects.values_list("id", "public_user_id")) == public_ids
