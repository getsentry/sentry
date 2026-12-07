from scm.manager import SourceCodeManager
from scm.types import Referrer, RepositoryId

from sentry import features
from sentry.models.organization import Organization
from sentry.scm.private.helpers import make_fetchers, record_count_metric

# Each provider moves Sentry's own features to scm-platform behind its own flag.
_PROVIDER_FLAGS = {
    "bitbucket": "organizations:scm-platform-bitbucket",
}


def new(organization_id: int, repository_id: RepositoryId, referrer: Referrer) -> SourceCodeManager:
    """Return a new SourceCodeManager instance."""
    fetchers = make_fetchers()
    return SourceCodeManager.make_client(
        organization_id,
        repository_id,
        referrer=referrer,
        fetch_repository=fetchers.fetch_repository,
        fetch_provider=fetchers.fetch_provider,
        record_count=record_count_metric,
    )


def uses_scm_platform(organization: Organization, provider: str) -> bool:
    """Whether Sentry's own features for a provider's repositories go through scm-platform.

    `provider` is an integration key, with or without the `integrations:` prefix.
    """
    flag = _PROVIDER_FLAGS.get(provider.removeprefix("integrations:"))
    return flag is not None and features.has(flag, organization)
