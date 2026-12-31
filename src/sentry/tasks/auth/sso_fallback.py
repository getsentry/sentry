from datetime import datetime

from django.conf import settings
from taskbroker_client.retry import Retry

from sentry import roles
from sentry.models.organizationmembermapping import OrganizationMemberMapping
from sentry.organizations.services.organization import organization_service
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import auth_control_tasks
from sentry.users.models.user import User
from sentry.utils.email import MessageBuilder
from sentry.utils.email.sanitize import sanitize_outbound_name


@instrumented_task(
    name="sentry.tasks.auth.email_owners_about_skipped_sso",
    namespace=auth_control_tasks,
    processing_deadline_duration=30,
    retry=Retry(times=3, delay=60, on=(Exception,)),
    silo_mode=SiloMode.CONTROL,
)
def email_owners_about_skipped_sso(
    organization_id: int, user_id: int, ip_address: str, skipped_at: str
) -> None:
    context = organization_service.get_organization_by_id(
        id=organization_id, include_projects=False, include_teams=False
    )
    user = User.objects.get_or_none(id=user_id)
    if context is None or user is None:
        return
    organization = context.organization

    owner_emails = (
        User.objects.filter(
            is_active=True,
            id__in=OrganizationMemberMapping.objects.filter(
                organization_id=organization_id, role=roles.get_top_dog().id
            ).values("user_id"),
        )
        .exclude(email="")
        .values_list("email", flat=True)
    )
    message = MessageBuilder(
        subject=(
            f"{settings.EMAIL_SUBJECT_PREFIX}An owner signed in to "
            f"{sanitize_outbound_name(organization.name)} without SSO"
        ),
        template="sentry/emails/sso-skipped.txt",
        html_template="sentry/emails/sso-skipped.html",
        type="organization.sso-skipped",
        context={
            "organization_name": organization.name,
            "email": user.email,
            "ip_address": ip_address,
            "datetime": datetime.fromisoformat(skipped_at),
            "audit_log_url": organization.absolute_url(f"/settings/{organization.slug}/audit-log/"),
            "login_url": organization.absolute_url(f"/auth/login/{organization.slug}/"),
        },
    )
    message.send_async(sorted(set(owner_emails)))
