from sentry.hybridcloud.models import ApiTokenReplica
from sentry.models.apiapplication import ApiApplication
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apiorganizationgrant import ApiOrganizationGrant
from sentry.models.apitoken import ApiToken
from sentry.models.authidentity import AuthIdentity
from sentry.models.authprovider import AuthProvider
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test


@control_silo_test
class TokenOrganizationReplicationTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.application = ApiApplication.objects.create(owner=self.user, name="app")
        self.other_organization = self.create_organization(owner=self.user)

    def replicate(self, token: ApiToken) -> ApiTokenReplica:
        with outbox_runner():
            token.save()
        with assume_test_silo_mode(SiloMode.CELL):
            return ApiTokenReplica.objects.get(apitoken_id=token.id)

    def test_token_without_a_choice_reaches_every_organization(self) -> None:
        personal = self.create_user_auth_token(self.user)
        ApiAuthorization.objects.create(user=self.user, application=self.application)
        app_token = ApiToken.objects.create(user=self.user, application=self.application)

        assert self.replicate(personal).organization_ids is None
        assert self.replicate(app_token).organization_ids is None

    def test_personal_token_uses_its_own_grants(self) -> None:
        provider = AuthProvider.objects.create(
            organization_id=self.organization.id, provider="dummy"
        )
        identity = AuthIdentity.objects.create(auth_provider=provider, user=self.user, ident="a")
        token = self.create_user_auth_token(self.user, all_organizations=False)
        ApiOrganizationGrant.objects.create(
            api_token=token, organization_id=self.organization.id, sso_identity=identity
        )
        ApiOrganizationGrant.objects.create(
            api_token=token, organization_id=self.other_organization.id
        )

        replica = self.replicate(token)

        assert replica.organization_ids is not None
        assert set(replica.organization_ids) == {self.organization.id, self.other_organization.id}
        assert replica.sso_identity_ids == [identity.id]

    def test_limited_token_without_grants_reaches_nothing(self) -> None:
        token = self.create_user_auth_token(self.user, all_organizations=False)

        assert self.replicate(token).organization_ids == []

    def test_app_token_uses_the_grants_of_its_authorization(self) -> None:
        # Created before the user limited the application.
        token = ApiToken.objects.create(user=self.user, application=self.application)
        authorization = ApiAuthorization.objects.create(
            user=self.user, application=self.application, all_organizations=False
        )
        ApiOrganizationGrant.objects.create(
            api_authorization=authorization, organization_id=self.organization.id
        )

        assert self.replicate(token).organization_ids == [self.organization.id]

    def test_limited_app_token_without_authorization_reaches_nothing(self) -> None:
        token = ApiToken.objects.create(
            user=self.user, application=self.application, all_organizations=False
        )

        assert self.replicate(token).organization_ids == []
