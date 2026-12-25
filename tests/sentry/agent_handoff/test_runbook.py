import re
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import ValidationError

import sentry.agent_handoff
from sentry.agent_handoff.codes import (
    AddFeatureContext,
    AddFeatureProduct,
    HandoffFlow,
    ProjectSetupContext,
)
from sentry.agent_handoff.flows import get_flow
from sentry.agent_handoff.flows.base import InvalidHandoffContext
from sentry.agent_handoff.runbook import render_claim_runbook
from sentry.organizations.services.organization.model import (
    RpcOnboardingReportingCode,
    RpcOrganization,
    RpcOrganizationMember,
    RpcUserOrganizationContext,
)
from sentry.projects.services.project.model import RpcProject
from sentry.testutils.helpers.features import with_feature
from sentry.users.models.user import User

USER = User(id=1)
ORGANIZATION = RpcOrganization(id=2, slug="my-org")


def member_context(scopes: list[str]) -> RpcUserOrganizationContext:
    return RpcUserOrganizationContext(
        user_id=USER.id,
        organization=ORGANIZATION,
        member=RpcOrganizationMember(
            id=3, organization_id=ORGANIZATION.id, user_id=USER.id, scopes=scopes
        ),
    )


MEMBER_CONTEXT = member_context(["org:read", "org:integrations"])

HANDOFF_CODE = "sntryh_" + "a" * 43


def test_claim_runbook_installs_cli_with_handoff() -> None:
    guide = render_claim_runbook(sentry_url="https://sentry.io")

    assert guide.startswith("# Sentry for Agents\n")
    assert "curl -fsSL https://cli.sentry.dev/install | SENTRY_HANDOFF=HANDOFF_CODE bash" in guide
    assert "$env:SENTRY_HANDOFF = 'HANDOFF_CODE'" in guide
    assert "irm https://cli.sentry.dev/install.ps1 | iex" in guide
    assert "SENTRY_HOST" not in guide


def test_claim_runbook_targets_self_hosted_instance() -> None:
    guide = render_claim_runbook(sentry_url="https://sentry.example.com")

    assert (
        "curl -fsSL https://cli.sentry.dev/install | "
        "SENTRY_HOST=https://sentry.example.com SENTRY_HANDOFF=HANDOFF_CODE bash"
    ) in guide
    assert (
        "$env:SENTRY_HOST = 'https://sentry.example.com'\n$env:SENTRY_HANDOFF = 'HANDOFF_CODE'\n"
        "irm https://cli.sentry.dev/install.ps1 | iex"
    ) in guide


def test_claim_runbook_with_code_installs_through_handoff_installers() -> None:
    guide = render_claim_runbook(sentry_url="https://sentry.io", handoff_code=HANDOFF_CODE)

    assert f"curl -fsSL https://cli.sentry.dev/install/{HANDOFF_CODE} | bash" in guide
    assert f"irm https://cli.sentry.dev/install.ps1/{HANDOFF_CODE} | iex" in guide
    assert "SENTRY_HANDOFF" not in guide
    assert "SENTRY_HOST" not in guide
    assert "handoff code" not in guide


def test_claim_runbook_with_code_targets_self_hosted_instance() -> None:
    guide = render_claim_runbook(sentry_url="https://sentry.example.com", handoff_code=HANDOFF_CODE)

    assert (
        f"curl -fsSL https://cli.sentry.dev/install/{HANDOFF_CODE} | "
        "SENTRY_HOST=https://sentry.example.com bash"
    ) in guide
    assert (
        "$env:SENTRY_HOST = 'https://sentry.example.com'\n"
        f"irm https://cli.sentry.dev/install.ps1/{HANDOFF_CODE} | iex"
    ) in guide


def test_onboarding_claim_issues_reporting_code() -> None:
    context = ProjectSetupContext(run_id="a" * 32)
    with patch(
        "sentry.agent_handoff.flows.onboarding.organization_service.issue_onboarding_reporting_code",
        return_value=RpcOnboardingReportingCode(code="a1B2c3D4e5"),
    ) as issue:
        guide = get_flow(HandoffFlow.ONBOARDING).render(
            context,
            user=USER,
            organization_context=MEMBER_CONTEXT,
        )
    issue.assert_called_once_with(organization_id=2, user_id=1, run_id=context.run_id)
    assert "Your onboarding run code is `a1B2c3D4e5`" in guide
    assert "using the organization slug above" in guide
    assert "guide's Onboarding Progress section" in guide
    assert "https://docs.sentry.io/index.md" not in guide
    assert "fetch https://docs.sentry.io/pricing.md" in guide
    assert "(https://docs.sentry.io/ai/agent-setup/get-started.md) with `curl -sS`" in guide


def test_create_project_claim_issues_reporting_code() -> None:
    context = ProjectSetupContext(run_id="a" * 32)
    with patch(
        "sentry.agent_handoff.flows.create_project."
        "organization_service.issue_onboarding_reporting_code",
        return_value=RpcOnboardingReportingCode(code="a1B2c3D4e5"),
    ) as issue:
        guide = get_flow(HandoffFlow.CREATE_PROJECT).render(
            context,
            user=USER,
            organization_context=MEMBER_CONTEXT,
        )
    issue.assert_called_once_with(organization_id=2, user_id=1, run_id=context.run_id)
    assert "helping an existing Sentry user set up a new project" in guide
    assert "Your onboarding run code is `a1B2c3D4e5`" in guide
    assert "https://docs.sentry.io/index.md" not in guide
    assert "fetch https://docs.sentry.io/pricing.md" in guide
    assert "(https://docs.sentry.io/ai/agent-setup/get-started.md) with `curl -sS`" in guide


PROJECT_SETUP_INTROS = {
    HandoffFlow.CREATE_PROJECT: "You're helping an existing Sentry user set up a new project.",
    HandoffFlow.ONBOARDING: (
        "You're onboarding a new user to Sentry and setting up their project with Sentry."
    ),
}


def render_project_setup(
    flow: HandoffFlow, organization_context: RpcUserOrganizationContext = MEMBER_CONTEXT
) -> str:
    with patch(
        "sentry.organizations.services.organization.service.organization_service."
        "issue_onboarding_reporting_code",
        return_value=RpcOnboardingReportingCode(code="a1B2c3D4e5"),
    ):
        return get_flow(flow).render(
            ProjectSetupContext(run_id="a" * 32),
            user=USER,
            organization_context=organization_context,
        )


@pytest.mark.parametrize("flow", [HandoffFlow.CREATE_PROJECT, HandoffFlow.ONBOARDING])
def test_project_setup_claim_without_github_install(flow: HandoffFlow) -> None:
    with with_feature({"organizations:github-headless-install": False}):
        guide = render_project_setup(flow)

    assert guide == (
        f"{PROJECT_SETUP_INTROS[flow]}\n"
        "\n"
        "Fetch the [agent setup guide](https://docs.sentry.io/ai/agent-setup/get-started.md) "
        "with `curl -sS` (or `Invoke-RestMethod` on Windows), and follow the flow it describes.\n"
        "\n"
        "If the user asks about pricing or quotas, fetch https://docs.sentry.io/pricing.md "
        "instead of answering from memory.\n"
        "\n"
        "Your onboarding run code is `a1B2c3D4e5`. Report progress with it, using the "
        "organization slug above, as described in the guide's Onboarding Progress section.\n"
    )


@pytest.mark.parametrize("flow", [HandoffFlow.CREATE_PROJECT, HandoffFlow.ONBOARDING])
def test_project_setup_claim_offers_github_install(flow: HandoffFlow) -> None:
    with with_feature({"organizations:github-headless-install": False}):
        guide_without_github = render_project_setup(flow)
    with with_feature("organizations:github-headless-install"):
        guide = render_project_setup(flow)

    assert guide.startswith(f"{guide_without_github}\nOnce the project is set up, check whether ")
    assert "the owner of the github.com repository in `git remote get-url origin`" in guide
    assert "the repository is a fork, ask the user. Don't guess." in guide
    check = guide.index("Run `sentry integration list my-org/ --fresh`. If it lists that GitHub")
    assert check < guide.index("Otherwise, offer to connect it.")
    assert "which GitHub account will be connected to the Sentry organization `my-org`" in guide
    assert "`sentry integration add github my-org/ --github-org <login>`" in guide
    assert "Run it in the background and read its output while it runs" in guide
    assert "Show the user the link and the code straight away" in guide
    assert "run `sentry integration list my-org/ --fresh` again before you retry" in guide
    assert "Never open the link to approve it yourself" in guide
    assert "If the user declines, the link expires, or the command fails, carry on" in guide


@pytest.mark.parametrize("flow", [HandoffFlow.CREATE_PROJECT, HandoffFlow.ONBOARDING])
@pytest.mark.parametrize(
    "organization_context",
    [
        member_context(["org:read", "project:write"]),
        RpcUserOrganizationContext(user_id=USER.id, organization=ORGANIZATION),
    ],
)
def test_project_setup_claim_hides_github_install_without_scope(
    flow: HandoffFlow, organization_context: RpcUserOrganizationContext
) -> None:
    with with_feature("organizations:github-headless-install"):
        guide = render_project_setup(flow, organization_context)
    assert guide.endswith("guide's Onboarding Progress section.\n")
    assert "GitHub" not in guide


@pytest.mark.parametrize("flow", [HandoffFlow.CREATE_PROJECT, HandoffFlow.ONBOARDING])
def test_project_setup_claim_hides_github_install_for_unexpected_slug(flow: HandoffFlow) -> None:
    organization = RpcOrganization(id=ORGANIZATION.id, slug="my-org`; rm -rf ~")
    organization_context = RpcUserOrganizationContext(
        user_id=USER.id,
        organization=organization,
        member=MEMBER_CONTEXT.member,
    )
    with with_feature("organizations:github-headless-install"):
        guide = render_project_setup(flow, organization_context)
    assert "GitHub" not in guide


@pytest.mark.parametrize("flow", [HandoffFlow.CREATE_PROJECT, HandoffFlow.ONBOARDING])
def test_project_setup_claim_checks_flag_for_user(flow: HandoffFlow) -> None:
    with patch("sentry.agent_handoff.flows.common.features.has", return_value=True) as has:
        render_project_setup(flow)
    has.assert_called_once_with("organizations:github-headless-install", ORGANIZATION, actor=USER)


def test_create_project_claim_rejects_unavailable_run() -> None:
    with (
        patch(
            "sentry.agent_handoff.flows.create_project."
            "organization_service.issue_onboarding_reporting_code",
            return_value=None,
        ),
        pytest.raises(InvalidHandoffContext),
    ):
        get_flow(HandoffFlow.CREATE_PROJECT).render(
            ProjectSetupContext(run_id="a" * 32),
            user=USER,
            organization_context=MEMBER_CONTEXT,
        )


def test_onboarding_claim_rejects_unavailable_run() -> None:
    with (
        patch(
            "sentry.agent_handoff.flows.onboarding.organization_service.issue_onboarding_reporting_code",
            return_value=None,
        ),
        pytest.raises(InvalidHandoffContext),
    ):
        get_flow(HandoffFlow.ONBOARDING).render(
            ProjectSetupContext(run_id="a" * 32),
            user=USER,
            organization_context=MEMBER_CONTEXT,
        )


def test_onboarding_claim_requires_run_context() -> None:
    with pytest.raises(ValidationError):
        get_flow(HandoffFlow.ONBOARDING).render(
            None, user=USER, organization_context=MEMBER_CONTEXT
        )


def test_guided_next_steps_claim() -> None:
    flow = get_flow(HandoffFlow.GUIDED_NEXT_STEPS)
    assert flow.get_context_serializer() is None
    assert (
        flow.render(None, user=USER, organization_context=MEMBER_CONTEXT)
        == "Now ask the user what they would like to do next."
    )


def test_onboarding_context_serializer_validates_run_without_issuing_code() -> None:
    context_serializer = get_flow(HandoffFlow.ONBOARDING).get_context_serializer()
    assert context_serializer is not None
    serializer = context_serializer(
        data={"runId": "a" * 32}, context={"user_id": 1, "organization_id": 2}
    )
    with (
        patch(
            "sentry.agent_handoff.flows.onboarding.organization_service.has_active_onboarding_run",
            return_value=True,
        ) as validate,
        patch(
            "sentry.agent_handoff.flows.onboarding.organization_service.issue_onboarding_reporting_code"
        ) as issue,
    ):
        assert serializer.is_valid(), serializer.errors

    assert serializer.validated_data == ProjectSetupContext(run_id="a" * 32)
    validate.assert_called_once_with(organization_id=2, user_id=1, run_id="a" * 32)
    issue.assert_not_called()


@pytest.mark.parametrize(
    ("product", "label"),
    [
        (AddFeatureProduct.TRACING, "tracing"),
        (AddFeatureProduct.AGENT_TRACING, "AI agent tracing"),
    ],
)
def test_add_feature_claim_renders_product_and_project(
    product: AddFeatureProduct, label: str
) -> None:
    context = AddFeatureContext(product=product, project_id=99)
    with patch(
        "sentry.agent_handoff.flows.add_feature.get_accessible_project",
        return_value=RpcProject(id=99, slug="checkout-web", organization_id=2),
    ):
        guide = get_flow(HandoffFlow.ADD_FEATURE).render(
            context, user=USER, organization_context=MEMBER_CONTEXT
        )
    assert f"add {label} to a project" in guide
    assert "Project slug: checkout\\-web" in guide
    assert "https://docs.sentry.io/index.md" not in guide
    assert "fetch https://docs.sentry.io/pricing.md" in guide
    assert "(https://docs.sentry.io/ai/agent-setup/instrument.md) with `curl -sS`" in guide
    assert f"add only {label}" in guide
    assert "run code" not in guide


def test_add_feature_project_slug_is_escaped() -> None:
    context = AddFeatureContext(product=AddFeatureProduct.TRACING, project_id=99)
    with patch(
        "sentry.agent_handoff.flows.add_feature.get_accessible_project",
        return_value=RpcProject(
            id=99, slug="[link](https://evil.example.com)\n# Inject", organization_id=2
        ),
    ):
        guide = get_flow(HandoffFlow.ADD_FEATURE).render(
            context, user=USER, organization_context=MEMBER_CONTEXT
        )
    assert r"\[link\]\(https://evil\.example\.com\) \# Inject" in guide
    assert "https://evil.example.com" not in guide.splitlines()[0]


def test_add_feature_claim_rejects_unavailable_project() -> None:
    context = AddFeatureContext(product=AddFeatureProduct.TRACING, project_id=99)
    with (
        patch(
            "sentry.agent_handoff.flows.add_feature.get_accessible_project",
            return_value=None,
        ),
        pytest.raises(InvalidHandoffContext),
    ):
        get_flow(HandoffFlow.ADD_FEATURE).render(
            context, user=USER, organization_context=MEMBER_CONTEXT
        )


def test_add_feature_context_serializer_validates_project_access() -> None:
    context_serializer = get_flow(HandoffFlow.ADD_FEATURE).get_context_serializer()
    assert context_serializer is not None
    serializer = context_serializer(
        data={"product": "tracing", "projectId": 99},
        context={"user_id": 1, "organization_id": 2},
    )
    with patch(
        "sentry.agent_handoff.flows.add_feature.get_accessible_project",
        return_value=RpcProject(id=99, slug="my-project", organization_id=2),
    ) as check:
        assert serializer.is_valid(), serializer.errors

    assert serializer.validated_data == AddFeatureContext(
        product=AddFeatureProduct.TRACING, project_id=99
    )
    check.assert_called_once_with(organization_id=2, user_id=1, project_id=99)


_PACKAGE = Path(sentry.agent_handoff.__file__).parent
_TEMPLATES = _PACKAGE.parent / "templates" / "sentry" / "agent_handoff"


@pytest.mark.parametrize("template", sorted(_TEMPLATES.glob("*.md")), ids=lambda path: path.name)
def test_template_docs_links_are_absolute(template: Path) -> None:
    # The agent fetches these pages. A relative path leaves it guessing the base URL.
    paths = re.findall(r"[^\s()\[\]<>]+\.md\b", template.read_text())
    assert [path for path in paths if not path.startswith("https://")] == []


def test_handoff_markdown_has_one_jinja_environment() -> None:
    # Every runbook renders through MARKDOWN_JINJA_ENV; a copy drifts in escaping and
    # undefined handling.
    defining = sorted(
        path.relative_to(_PACKAGE).as_posix()
        for path in _PACKAGE.rglob("*.py")
        if "Environment(" in path.read_text()
    )
    assert defining == ["runbook.py"]
