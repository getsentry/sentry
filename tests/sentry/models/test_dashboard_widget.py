from sentry.models.dashboard_widget import DISPLAY_TYPE_CONFIG, DashboardWidgetDisplayTypes


def test_every_display_type_has_a_config() -> None:
    assert set(DISPLAY_TYPE_CONFIG) == {type_id for type_id, _ in DashboardWidgetDisplayTypes.TYPES}
