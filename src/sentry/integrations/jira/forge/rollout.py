from sentry import options
from sentry.options.rollout import in_rollout_group


def in_forge_rollout(integration_id: int, listed_option: str, rate_option: str) -> bool:
    """
    Whether a Jira integration that still has a Connect secret is switched to Forge for
    one gate: listed in `listed_option`, or inside the `rate_option` share. Both rates
    bucket integrations the same way, so an integration keeps its bucket as a rate grows.
    An excluded integration stays on Connect for every gate, whatever the lists and rates say.
    """
    if integration_id in options.get("jira.forge.excluded-integration-ids"):
        return False
    return integration_id in options.get(listed_option) or in_rollout_group(
        rate_option, f"jira-forge:{integration_id}"
    )
