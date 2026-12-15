import meteorjson as orjson
import sentry_sdk
from django.http import HttpResponse
from rest_framework.request import Request

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import DEFAULT_DURATION_BUDGET, cell_silo_endpoint
from sentry.api.bases.project import ProjectEndpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.auth.principal import acting_user_id
from sentry.grouping.api import load_grouping_config
from sentry.grouping.grouping_info import get_grouping_info
from sentry.interfaces.stacktrace import StacktraceOrder
from sentry.models.project import Project
from sentry.services import eventstore
from sentry.users.services.user_option import user_option_service
from sentry.users.services.user_option.service import get_option_from_list


@cell_silo_endpoint
class EventGroupingInfoEndpoint(ProjectEndpoint):
    owner = ApiOwner.ISSUES
    max_acceptable_duration = DEFAULT_DURATION_BUDGET
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }

    def get(self, request: Request, project: Project, event_id: str) -> HttpResponse:
        """
        Returns the grouping information for an event
        `````````````````````````````````````````````

        This endpoint returns a JSON dump of the metadata that went into the
        grouping algorithm.
        """
        event = eventstore.backend.get_event_by_id(project.id, event_id)
        if event is None:
            raise ResourceDoesNotExist

        sentry_sdk.set_attribute("event.type", event.get_event_type())

        grouping_config = load_grouping_config(event.get_grouping_config())

        # We want the stacktraces in the grouping info to match the issue details page's main
        # stacktrace, which by default is upside down compared to the event JSON. Therefore, unless
        # user has set a preference to prevent it, we want to flip the grouping info stacktraces,
        # too.
        user_id = acting_user_id(request.user)
        user_options = (
            user_option_service.get_many(filter={"user_ids": [user_id]})
            if user_id is not None
            else []
        )
        should_reverse_stacktraces = (
            get_option_from_list(user_options, key="stacktrace_order")
            != StacktraceOrder.MOST_RECENT_LAST
        )
        # Create an instance-level copy so we don't mutate the class-level dict,
        # which is shared across all instances of this config.
        grouping_config.initial_context = {
            **grouping_config.initial_context,
            "reverse_stacktraces": should_reverse_stacktraces,
        }

        grouping_info = get_grouping_info(grouping_config, project, event)

        return HttpResponse(
            orjson.dumps(grouping_info, option=orjson.OPT_UTC_Z), content_type="application/json"
        )
