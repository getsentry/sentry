from rest_framework.exceptions import NotFound

from sentry.integrations.aws.client import AWS_NOT_CONFIGURED_MESSAGE
from sentry.integrations.aws.integration import get_cell_principal_arn
from sentry.integrations.models.aws_seer_external_id import AwsSeerExternalId
from sentry.integrations.services.aws_seer import aws_seer_service
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import all_silo_test, assume_test_silo_mode_of

PRINCIPAL_ARN = "arn:aws:iam::987654321098:role/SeerWorkload"


@all_silo_test
class AwsSeerServiceTest(TestCase):
    def test_provisions_a_stable_external_id(self) -> None:
        external_id = aws_seer_service.get_or_create_external_id(
            organization_id=self.organization.id
        )
        assert (
            aws_seer_service.get_or_create_external_id(organization_id=self.organization.id)
            == external_id
        )
        with assume_test_silo_mode_of(AwsSeerExternalId):
            assert (
                AwsSeerExternalId.objects.get(organization_id=self.organization.id).external_id
                == external_id
            )

    def test_preserves_the_installed_external_id(self) -> None:
        external_id = "4ac3cd27-498b-4fe6-833e-4675b8b810b8"
        self.create_integration(
            organization=self.organization,
            provider="aws",
            external_id=str(self.organization.id),
            oi_params={"config": {"external_id": external_id}},
        )
        assert (
            aws_seer_service.get_or_create_external_id(organization_id=self.organization.id)
            == external_id
        )

    def test_principal_arn_comes_from_cell(self) -> None:
        with self.options({"aws-seer.principal-arn": PRINCIPAL_ARN}):
            assert aws_seer_service.get_principal_arn(organization_id=self.organization.id) == (
                PRINCIPAL_ARN
            )
            assert get_cell_principal_arn(self.organization.id) == PRINCIPAL_ARN

    def test_principal_arn_is_none_when_cell_is_unconfigured(self) -> None:
        for value in ["", "arn:aws:iam::987654321098:user/not-a-role"]:
            with self.subTest(value=value), self.options({"aws-seer.principal-arn": value}):
                assert aws_seer_service.get_principal_arn(organization_id=self.organization.id) is (
                    None
                )
                with self.assertRaisesMessage(NotFound, AWS_NOT_CONFIGURED_MESSAGE):
                    get_cell_principal_arn(self.organization.id)
