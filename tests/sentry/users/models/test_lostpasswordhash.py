from datetime import timedelta

from django.core import mail
from django.urls import reverse
from django.utils import timezone

from sentry.testutils.cases import TestCase
from sentry.testutils.silo import control_silo_test
from sentry.users.models.lostpasswordhash import LostPasswordHash
from sentry.users.services.lost_password_hash import lost_password_hash_service


@control_silo_test
class LostPasswordTest(TestCase):
    def test_send_recover_mail(self) -> None:
        password_hash = LostPasswordHash.objects.create(user=self.user)

        with self.options({"system.url-prefix": "http://testserver"}), self.tasks():
            LostPasswordHash.send_recover_password_email(self.user, password_hash.hash, "1.1.1.1")

        assert len(mail.outbox) == 1
        msg = mail.outbox[0]
        assert msg.to == [self.user.email]
        assert msg.subject == "[Sentry]Password Recovery"
        url = "http://testserver" + reverse(
            "sentry-account-recover-confirm",
            args=[password_hash.user_id, password_hash.hash],
        )
        assert url in msg.body

    def test_send_relocation_mail(self) -> None:
        password_hash = LostPasswordHash.objects.create(user=self.user)

        with self.options({"system.url-prefix": "http://testserver"}), self.tasks():
            LostPasswordHash.send_relocate_account_email(self.user, password_hash.hash, ["testorg"])

        assert len(mail.outbox) == 1
        msg = mail.outbox[0]
        assert msg.to == [self.user.email]
        assert (
            msg.subject == "[Sentry]Set Username and Password for Your Relocated Sentry.io Account"
        )
        url = "http://testserver" + reverse(
            "sentry-account-relocate-confirm",
            args=[password_hash.user_id, password_hash.hash],
        )
        assert msg.body.startswith(
            "The following Sentry organizations that you are a member of have been migrated onto sentry.io:\n\n* testorg\n\n\nTo continue with using these accounts at their new location, please claim your account with sentry.io.\n\nClaim Account"
        )
        assert url in msg.body

    def test_lasts_an_hour_by_default(self) -> None:
        password_hash = LostPasswordHash.objects.create(user=self.user)
        assert password_hash.is_valid()

        password_hash.date_added = timezone.now() - timedelta(hours=2)
        assert not password_hash.is_valid()

    def test_issue_set_password_outlasts_an_hour(self) -> None:
        old = LostPasswordHash.objects.create(user=self.user)

        password_hash = LostPasswordHash.issue_set_password(
            self.user.id, timezone.now() + timedelta(days=3)
        )

        assert password_hash.id == old.id
        assert password_hash.hash != old.hash
        password_hash.date_added = timezone.now() - timedelta(days=2)
        assert password_hash.is_valid()
        password_hash.expires_at = timezone.now() - timedelta(seconds=1)
        assert not password_hash.is_valid()

    def test_renewing_an_expired_set_password_link_lasts_an_hour(self) -> None:
        password_hash = LostPasswordHash.issue_set_password(
            self.user.id, timezone.now() + timedelta(days=3)
        )
        password_hash.expires_at = timezone.now() - timedelta(seconds=1)
        password_hash.save()

        renewed = lost_password_hash_service.get_or_create(user_id=self.user.id)

        assert renewed.hash != password_hash.hash
        stored = LostPasswordHash.objects.get(id=password_hash.id)
        assert stored.expires_at is None
        assert stored.is_valid()
