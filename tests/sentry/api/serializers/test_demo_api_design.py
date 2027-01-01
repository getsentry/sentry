from sentry.api.serializers import serialize
from sentry.api.serializers.models.demo_api_design import DemoProjectSerializer
from sentry.testutils.cases import TestCase


class DemoProjectSerializerTest(TestCase):
    def test_returns_id_as_string(self) -> None:
        project = self.create_project(slug="demo", name="Demo")

        assert serialize(project, self.user, DemoProjectSerializer()) == {
            "id": str(project.id),
            "slug": "demo",
            "name": "Demo",
        }
