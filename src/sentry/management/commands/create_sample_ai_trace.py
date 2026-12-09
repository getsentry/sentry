from datetime import timedelta
from itertools import cycle, islice
from typing import cast

from django.core.management.base import BaseCommand, CommandError, CommandParser


class Command(BaseCommand):
    help = (
        "Creates sample AI agent traces (an agent answering 'What's the weather in <city>?' "
        "with tool calls, token usage and costs) and stores them in EAP."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        from sentry.ai_monitoring.sample_trace import DEFAULT_MODEL, SAMPLE_MODELS

        parser.add_argument("--project", help="project ID or team-slug/project-slug")
        parser.add_argument(
            "--count", type=int, default=1, help="number of traces, spread over the last hour"
        )
        parser.add_argument(
            "--city", help="city to ask about; without it, traces cycle through sample cities"
        )
        parser.add_argument("--model", choices=sorted(SAMPLE_MODELS), default=DEFAULT_MODEL)
        parser.add_argument(
            "--tool-error",
            action="store_true",
            help="fail the first weather lookup so the agent retries it",
        )

    def handle(self, **options: object) -> None:
        from django.conf import settings
        from django.utils import timezone

        from sentry.ai_monitoring.sample_trace import (
            CITY_COORDINATES,
            build_sample_ai_trace,
            store_sample_ai_trace,
        )
        from sentry.ai_monitoring.utils import get_conversation_url
        from sentry.models.project import Project
        from sentry.receivers.core import DEFAULT_SENTRY_PROJECT_ID

        project_option = cast(str | None, options["project"])
        if not project_option:
            project = Project.objects.get(id=settings.SENTRY_PROJECT or DEFAULT_SENTRY_PROJECT_ID)
        elif project_option.isdigit():
            project = Project.objects.get(id=int(project_option))
        elif "/" in project_option:
            team_slug, project_slug = project_option.split("/", 1)
            project = Project.objects.get(slug=project_slug, teams__slug=team_slug)
        else:
            raise CommandError(
                "Project must be specified as team-slug/project-slug or a project id"
            )

        count = cast(int, options["count"])
        if count < 1:
            raise CommandError("--count must be at least 1")

        city = cast(str | None, options["city"])
        cities = [city] if city else list(CITY_COORDINATES)
        organization = project.organization
        now = timezone.now()

        for i, trace_city in enumerate(islice(cycle(cities), count)):
            trace = build_sample_ai_trace(
                project,
                # Spread traces over the last hour so the AI Agents charts show a series.
                end=now - timedelta(seconds=i * 3600 / count),
                city=trace_city,
                model=cast(str, options["model"]),
                tool_error=cast(bool, options["tool_error"]),
            )
            stored = store_sample_ai_trace(trace.spans)
            trace_url = organization.absolute_url(
                f"/organizations/{organization.slug}/explore/traces/trace/{trace.trace_id}/"
            )
            self.stdout.write(f"Trace created ({stored} spans, {trace_city}): {trace_url}")
            self.stdout.write(
                "  Conversation: "
                + get_conversation_url(organization, trace.conversation_id, project.id)
            )

        agents_url = organization.absolute_url(
            f"/organizations/{organization.slug}/insights/ai-agents/",
            query=f"project={project.id}",
        )
        self.stdout.write(f"AI Agents: {agents_url}")
        self.stdout.write("Snuba's eap_items consumer stores the spans a few seconds after this.")
