from sentry import features
from sentry.models.organization import Organization
from sentry.users.models.user import User


def is_classifiers_enabled(organization: Organization, actor: User | None = None) -> bool:
    return features.has("organizations:classifiers-ui", organization, actor=actor)
