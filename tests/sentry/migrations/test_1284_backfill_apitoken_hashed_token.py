from datetime import date
import hashlib
import importlib
from unittest import mock

from django.db import router
from django.db.migrations.state import StateApps

from sentry.silo.safety import unguarded_write
from sentry.testutils.cases import TestMigrations
from sentry.testutils.silo import control_silo_test

# A leading digit is legal in a module name but not in the dotted path mock.patch parses,
# so the module has to be imported by hand to patch anything on it.
migration = importlib.import_module("sentry.migrations.1284_backfill_apitoken_hashed_token")


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@control_silo_test
class BackfillApiTokenHashedTokenTest(TestMigrations):
    app = "sentry"
    # sentry_apitoken lives in the control database. The migration reaches it only
    # through its table hint: without one, RunPython runs on "default" alone and
    # these hashes stay null.
    connection = "control"
    run_until = date(2026, 12, 25)
    migrate_from = "1283_add_exposedtokenpartnerfinding"
    migrate_to = "1284_backfill_apitoken_hashed_token"

    def setUp(self) -> None:
        # Spreads the tokens over several batches.
        with mock.patch.object(migration, "BATCH_SIZE", 2):
            super().setUp()

    def setup_before_migration(self, apps: StateApps) -> None:
        ApiToken = apps.get_model("sentry", "ApiToken")
        User = apps.get_model("sentry", "User")
        user = User.objects.create(username="token-owner")

        def create(token: str, hashed_token: str | None) -> int:
            # Historical models write no outboxes, and replicas don't matter here.
            with unguarded_write(using=router.db_for_write(ApiToken)):
                return ApiToken.objects.create(
                    user_id=user.id,
                    token=token,
                    hashed_token=hashed_token,
                    refresh_token=None,
                    token_last_characters=token[-4:],
                ).id

        # A token whose hash is already held by another token is left alone. It comes
        # first, so the rows after it show that the failed update doesn't stop the rest.
        create("f" * 64, sha256("e" * 64))
        self.taken = create("e" * 64, None)
        self.unhashed = {
            create("a" * 64, None): "a" * 64,
            create("b" * 64, None): "b" * 64,
            create("sntryu_" + "c" * 64, None): "sntryu_" + "c" * 64,
        }
        self.hashed = create("d" * 64, sha256("d" * 64))

    def test(self) -> None:
        ApiToken = self.apps.get_model("sentry", "ApiToken")

        for token_id, plaintext in self.unhashed.items():
            assert ApiToken.objects.get(id=token_id).hashed_token == sha256(plaintext)
        assert ApiToken.objects.get(id=self.hashed).hashed_token == sha256("d" * 64)
        assert ApiToken.objects.get(id=self.taken).hashed_token is None
