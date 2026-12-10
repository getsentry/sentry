from sentry import features
from sentry.models.organization import Organization
from sentry.users.models.user import User


def is_classifiers_enabled(organization: Organization, actor: User | None = None) -> bool:
    """
    Check if telemetry classifiers are enabled for the given organization.
    """
    return features.has("organizations:classifiers-ui", organization, actor=actor)
