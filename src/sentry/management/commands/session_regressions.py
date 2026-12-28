from django.core.management.base import BaseCommand, CommandError, CommandParser


class Command(BaseCommand):
    help = (
        "Runs the session regression detector now, for one project or every project of an "
        "organization, and prints the issues it opened, updated and resolved."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        target = parser.add_mutually_exclusive_group(required=True)
        target.add_argument("--project", help="project id or org-slug/project-slug")
        target.add_argument("--organization", help="organization id or slug: all its projects")
        parser.add_argument(
            "--window-end",
            help="end of the (last) day to evaluate, ISO 8601 (default: now); the baseline is "
            "the 7 days before it",
        )
        parser.add_argument(
            "--nights",
            type=int,
            default=1,
            help="evaluate this many nights in order, ending at --window-end",
        )
        parser.add_argument(
            "--min-sessions", type=int, help="fewest sessions in a window for a rate to count"
        )
        parser.add_argument("--case-delta", type=float, help="share change that opens an issue")
        parser.add_argument("--case-z", type=float, help="z-score that opens an issue")
        parser.add_argument(
            "--force",
            action="store_true",
            help="run even when organizations:sessions-v2 is off for the organization",
        )

    def handle(self, **options: object) -> None:
        from datetime import datetime, timedelta

        from django.utils import timezone

        from sentry import features
        from sentry.issues.status_change_message import StatusChangeMessage
        from sentry.models.organization import Organization
        from sentry.models.project import Project
        from sentry.sessions_v2.detector import run_session_regression_detector
        from sentry.sessions_v2.regressions import thresholds_with

        projects: list[Project]
        if options["project"]:
            ref = str(options["project"])
            if "/" in ref:
                org_slug, project_slug = ref.split("/", 1)
                projects = list(
                    Project.objects.filter(organization__slug=org_slug, slug=project_slug)
                )
            else:
                projects = list(Project.objects.filter(id=int(ref)))
        else:
            ref = str(options["organization"])
            lookup = {"id": int(ref)} if ref.isdigit() else {"slug": ref}
            organization = Organization.objects.filter(**lookup).get_or_none()
            if organization is None:
                raise CommandError(f"No organization {ref}")
            projects = list(Project.objects.filter(organization_id=organization.id))
        if not projects:
            raise CommandError("No project found")

        last = (
            datetime.fromisoformat(str(options["window_end"]))
            if options["window_end"]
            else timezone.now()
        )
        nights = int(str(options["nights"]))
        thresholds = thresholds_with(
            min_sessions=options["min_sessions"],
            case_delta=options["case_delta"],
            case_z=options["case_z"],
        )
        for project in projects:
            if not options["force"] and not features.has(
                "organizations:sessions-v2", project.organization
            ):
                self.stderr.write(f"{project.slug}: organizations:sessions-v2 is off (use --force)")
                continue
            for night in range(nights - 1, -1, -1):
                window_end = last - timedelta(days=night)
                evaluation, results = run_session_regression_detector(
                    project, window_end, thresholds
                )
                self.stdout.write(
                    f"{project.slug} {window_end:%Y-%m-%d %H:%M}: "
                    f"{len(evaluation.regressions)} regression(s)"
                )
                for key, result in sorted(results.items(), key=lambda item: str(item[0])):
                    if isinstance(result.result, StatusChangeMessage):
                        self.stdout.write(f"  resolved  {key}")
                        continue
                    regression = evaluation.regressions[str(key)]
                    finding = regression.finding
                    split = " × ".join(f"{t['key']}={t['value']}" for t in finding["split"])
                    self.stdout.write(
                        f"  regressed {key} in {regression.release or '(all releases)'}: "
                        f"{finding['baseline']} -> {finding['current']} "
                        f"(z {finding['zScore']}){' by ' + split if split else ''}"
                    )
