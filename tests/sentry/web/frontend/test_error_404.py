from django.urls import reverse

from sentry.testutils.cases import TestCase
from sentry.testutils.silo import all_silo_test


@all_silo_test
class Error404Test(TestCase):
    def test_renders(self) -> None:
        resp = self.client.get(reverse("error-404"))
        assert resp.status_code == 404
        self.assertTemplateUsed(resp, "sentry/404.html")

    def test_extends_under_the_ios_notch_with_safe_area_variables(self) -> None:
        resp = self.client.get(reverse("error-404"))

        self.assertContains(resp, "viewport-fit=cover", status_code=404)
        for side in ("top", "right", "bottom", "left"):
            self.assertContains(
                resp, f"--safe-area-{side}: env(safe-area-inset-{side}, 0px);", status_code=404
            )
