from sentry.runner.commands.users import users
from sentry.testutils.cases import CliTestCase
from sentry.testutils.silo import control_silo_test
from sentry.users.models.lostpasswordhash import LostPasswordHash
from sentry.users.models.user import User
from sentry.utils import json


@control_silo_test
class UsersCommandTestCase(CliTestCase):
    command = users

    def setUp(self) -> None:
        super().setUp()
        self.admin = self.create_user("admin@example.com", is_superuser=True, is_staff=True)
        self.member = self.create_user("member@example.com")


@control_silo_test
class UsersListTest(UsersCommandTestCase):
    def test_list_table(self) -> None:
        rv = self.invoke("list")
        assert rv.exit_code == 0, rv.output
        assert "admin@example.com" in rv.output
        assert "member@example.com" in rv.output
        assert rv.output.splitlines()[0].startswith("ID")

    def test_list_filters_status(self) -> None:
        self.member.update(is_active=False)

        rv = self.invoke("list", "--status=inactive")
        assert rv.exit_code == 0, rv.output
        assert "member@example.com" in rv.output
        assert "admin@example.com" not in rv.output

        rv = self.invoke("list", "--status=active")
        assert "member@example.com" not in rv.output
        assert "admin@example.com" in rv.output

    def test_list_filters_superuser(self) -> None:
        rv = self.invoke("list", "--superuser")
        assert "admin@example.com" in rv.output
        assert "member@example.com" not in rv.output

        rv = self.invoke("list", "--no-superuser")
        assert "admin@example.com" not in rv.output
        assert "member@example.com" in rv.output

    def test_list_json_and_limit(self) -> None:
        rv = self.invoke("list", "--format=json", "--limit=1")
        assert rv.exit_code == 0, rv.output
        data = json.loads(rv.output)
        assert len(data) == 1
        assert data[0]["username"] == "admin@example.com"
        assert data[0]["is_superuser"] is True

    def test_list_excludes_sentry_app_users(self) -> None:
        app_user = self.create_user("app@example.com")
        app_user.update(is_sentry_app=True)
        rv = self.invoke("list")
        assert "app@example.com" not in rv.output

    def test_list_empty(self) -> None:
        rv = self.invoke("list", "--status=inactive")
        assert rv.exit_code == 0, rv.output
        assert "No users found." in rv.output


@control_silo_test
class UsersShowTest(UsersCommandTestCase):
    def test_show_by_username(self) -> None:
        rv = self.invoke("show", "member@example.com")
        assert rv.exit_code == 0, rv.output
        assert "username: member@example.com" in rv.output
        assert "is_superuser: False" in rv.output
        assert "has_2fa: False" in rv.output

    def test_show_json(self) -> None:
        rv = self.invoke("show", "admin@example.com", "--format=json")
        assert rv.exit_code == 0, rv.output
        assert json.loads(rv.output)["is_staff"] is True

    def test_show_inactive_user(self) -> None:
        self.member.update(is_active=False)
        rv = self.invoke("show", "member@example.com")
        assert rv.exit_code == 0, rv.output
        assert "is_active: False" in rv.output

    def test_show_unknown_user(self) -> None:
        rv = self.invoke("show", "nobody@example.com")
        assert rv.exit_code != 0
        assert "No user matching `nobody@example.com`" in rv.output


@control_silo_test
class UsersActivationTest(UsersCommandTestCase):
    def test_deactivate_and_activate(self) -> None:
        self.member.refresh_session_nonce()
        self.member.save()
        old_nonce = User.objects.get(id=self.member.id).session_nonce

        rv = self.invoke("deactivate", "member@example.com")
        assert rv.exit_code == 0, rv.output
        member = User.objects.get(id=self.member.id)
        assert not member.is_active
        assert member.session_nonce != old_nonce

        rv = self.invoke("activate", "member@example.com")
        assert rv.exit_code == 0, rv.output
        assert User.objects.get(id=self.member.id).is_active

    def test_deactivate_is_idempotent(self) -> None:
        self.member.update(is_active=False)
        rv = self.invoke("deactivate", "member@example.com")
        assert rv.exit_code == 0, rv.output
        assert "already inactive" in rv.output

    def test_activate_is_idempotent(self) -> None:
        rv = self.invoke("activate", "member@example.com")
        assert rv.exit_code == 0, rv.output
        assert "already active" in rv.output

    def test_cannot_deactivate_last_superuser(self) -> None:
        rv = self.invoke("deactivate", "admin@example.com")
        assert rv.exit_code != 0
        assert "last active superuser" in rv.output
        assert User.objects.get(id=self.admin.id).is_active

    def test_force_deactivate_last_superuser(self) -> None:
        rv = self.invoke("deactivate", "admin@example.com", "--force")
        assert rv.exit_code == 0, rv.output
        assert not User.objects.get(id=self.admin.id).is_active

    def test_can_deactivate_superuser_when_another_exists(self) -> None:
        self.create_user("admin2@example.com", is_superuser=True, is_staff=True)
        rv = self.invoke("deactivate", "admin@example.com")
        assert rv.exit_code == 0, rv.output
        assert not User.objects.get(id=self.admin.id).is_active


@control_silo_test
class UsersSetPasswordTest(UsersCommandTestCase):
    def test_set_password(self) -> None:
        LostPasswordHash.objects.create(user=self.member)
        self.member.update(is_password_expired=True)
        old_nonce = User.objects.get(id=self.member.id).session_nonce

        rv = self.invoke("set-password", "member@example.com", "--password=n3w-Passw0rd!")
        assert rv.exit_code == 0, rv.output

        member = User.objects.get(id=self.member.id)
        assert member.check_password("n3w-Passw0rd!")
        assert not member.is_password_expired
        assert member.last_password_change is not None
        assert member.session_nonce != old_nonce
        assert not LostPasswordHash.objects.filter(user=member).exists()

    def test_set_password_prompt(self) -> None:
        rv = self.invoke(
            "set-password", "member@example.com", input="n3w-Passw0rd!\nn3w-Passw0rd!\n"
        )
        assert rv.exit_code == 0, rv.output
        assert User.objects.get(id=self.member.id).check_password("n3w-Passw0rd!")

    def test_set_password_inactive_user(self) -> None:
        self.member.update(is_active=False)
        rv = self.invoke("set-password", "member@example.com", "--password=n3w-Passw0rd!")
        assert rv.exit_code == 0, rv.output
        assert User.objects.get(id=self.member.id).check_password("n3w-Passw0rd!")


@control_silo_test
class UsersPromoteDemoteTest(UsersCommandTestCase):
    def test_promote(self) -> None:
        rv = self.invoke("promote", "member@example.com")
        assert rv.exit_code == 0, rv.output
        member = User.objects.get(id=self.member.id)
        assert member.is_superuser
        assert member.is_staff

    def test_promote_inactive_user_fails(self) -> None:
        self.member.update(is_active=False)
        rv = self.invoke("promote", "member@example.com")
        assert rv.exit_code != 0
        assert "inactive" in rv.output
        assert not User.objects.get(id=self.member.id).is_superuser

    def test_promote_is_idempotent(self) -> None:
        rv = self.invoke("promote", "admin@example.com")
        assert rv.exit_code == 0, rv.output
        assert "already a superuser" in rv.output

    def test_demote(self) -> None:
        self.create_user("admin2@example.com", is_superuser=True, is_staff=True)
        rv = self.invoke("demote", "admin@example.com")
        assert rv.exit_code == 0, rv.output
        admin = User.objects.get(id=self.admin.id)
        assert not admin.is_superuser
        assert not admin.is_staff

    def test_cannot_demote_last_superuser(self) -> None:
        rv = self.invoke("demote", "admin@example.com")
        assert rv.exit_code != 0
        assert "last active superuser" in rv.output
        assert User.objects.get(id=self.admin.id).is_superuser

    def test_force_demote_last_superuser(self) -> None:
        rv = self.invoke("demote", "admin@example.com", "--force")
        assert rv.exit_code == 0, rv.output
        assert not User.objects.get(id=self.admin.id).is_superuser

    def test_demote_non_superuser_is_noop(self) -> None:
        rv = self.invoke("demote", "member@example.com")
        assert rv.exit_code == 0, rv.output
        assert "not a superuser" in rv.output
