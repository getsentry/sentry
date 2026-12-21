from sentry.deletions.models.scheduleddeletion import ScheduledDeletion
from sentry.deletions.tasks.hybrid_cloud import schedule_hybrid_cloud_foreign_key_jobs
from sentry.deletions.tasks.scheduled import run_scheduled_deletions_control
from sentry.models.apiapplication import ApiApplication, ApiApplicationStatus
from sentry.models.apigrant import ApiGrant
from sentry.models.apitoken import ApiToken
from sentry.sentry_apps.models.servicehook import ServiceHook
from sentry.service_accounts.models import ServiceAccountToken, ServiceAccountTokenReplica
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TransactionTestCase
from sentry.testutils.hybrid_cloud import HybridCloudTestMixin
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test


@control_silo_test
class DeleteApiApplicationTest(TransactionTestCase, HybridCloudTestMixin):
    def test_simple(self) -> None:
        app = ApiApplication.objects.create(
            owner=self.user, status=ApiApplicationStatus.pending_deletion
        )
        ApiToken.objects.create(application=app, user=self.user)
        ApiGrant.objects.create(application=app, user=self.user, redirect_uri="http://example.com")
        service_hook = self.create_service_hook(application=app)
        sh_id = service_hook.id

        ScheduledDeletion.schedule(instance=app, days=0)

        with self.tasks(), outbox_runner():
            run_scheduled_deletions_control()

        assert not ApiApplication.objects.filter(id=app.id).exists()
        assert not ApiGrant.objects.filter(application=app).exists()
        assert not ApiToken.objects.filter(application=app).exists()
        with assume_test_silo_mode(SiloMode.CELL):
            assert ServiceHook.objects.filter(id=sh_id).exists()

        with self.tasks(), assume_test_silo_mode(SiloMode.CELL):
            schedule_hybrid_cloud_foreign_key_jobs()
            assert not ServiceHook.objects.filter(id=sh_id).exists()

    def test_deletes_service_account_oauth_tokens(self) -> None:
        app = ApiApplication.objects.create(
            owner=self.user, status=ApiApplicationStatus.pending_deletion
        )
        service_account = self.create_service_account(organization=self.organization)
        with outbox_runner():
            oauth_token = self.create_service_account_token(
                service_account=service_account,
                organization_id=self.organization.id,
                name="oauth",
                token_hashed="a" * 64,
                token_last_characters="aaaa",
                application=app,
            )
            settings_token = self.create_service_account_token(
                service_account=service_account,
                organization_id=self.organization.id,
                name="settings",
                token_hashed="b" * 64,
                token_last_characters="bbbb",
            )

        ScheduledDeletion.schedule(instance=app, days=0)

        with self.tasks(), outbox_runner():
            run_scheduled_deletions_control()

        assert not ServiceAccountToken.objects.filter(id=oauth_token.id).exists()
        assert ServiceAccountToken.objects.filter(id=settings_token.id).exists()
        with self.tasks(), assume_test_silo_mode(SiloMode.CELL):
            schedule_hybrid_cloud_foreign_key_jobs()
            assert not ServiceAccountTokenReplica.objects.filter(token_id=oauth_token.id).exists()
            assert ServiceAccountTokenReplica.objects.filter(token_id=settings_token.id).exists()

    def test_simple_custom_scheme_replay_debugger(self) -> None:
        app = ApiApplication.objects.create(
            owner=self.user,
            status=ApiApplicationStatus.pending_deletion,
            redirect_uris="sentry-replay-debugger://sentry.io/auth",
        )
        ApiToken.objects.create(application=app, user=self.user)
        ApiGrant.objects.create(
            application=app,
            user=self.user,
            redirect_uri="sentry-replay-debugger://sentry.io/auth",
        )
        service_hook = self.create_service_hook(application=app)
        sh_id = service_hook.id

        ScheduledDeletion.schedule(instance=app, days=0)

        with self.tasks(), outbox_runner():
            run_scheduled_deletions_control()

        assert not ApiApplication.objects.filter(id=app.id).exists()
        assert not ApiGrant.objects.filter(application=app).exists()
        assert not ApiToken.objects.filter(application=app).exists()
        with assume_test_silo_mode(SiloMode.CELL):
            assert ServiceHook.objects.filter(id=sh_id).exists()

        with self.tasks(), assume_test_silo_mode(SiloMode.CELL):
            schedule_hybrid_cloud_foreign_key_jobs()
            assert not ServiceHook.objects.filter(id=sh_id).exists()

    def test_skip_active(self) -> None:
        app = ApiApplication.objects.create(owner=self.user, status=ApiApplicationStatus.active)
        ApiToken.objects.create(application=app, user=self.user)
        ApiGrant.objects.create(application=app, user=self.user, redirect_uri="http://example.com")

        ScheduledDeletion.schedule(instance=app, days=0)

        with self.tasks(), outbox_runner():
            run_scheduled_deletions_control()

        assert ApiApplication.objects.filter(id=app.id).exists()
        assert ApiGrant.objects.filter(application=app).exists()
        assert ApiToken.objects.filter(application=app).exists()
