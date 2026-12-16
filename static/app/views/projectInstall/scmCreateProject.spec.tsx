import {Outlet} from 'react-router';
import {AgenticProgressRunFixture} from 'sentry-fixture/agenticProgressRun';
import {AutomationFixture} from 'sentry-fixture/automations';
import {DetectedPlatformFixture} from 'sentry-fixture/detectedPlatform';
import {IssueStreamDetectorFixture} from 'sentry-fixture/detectors';
import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';
import {ProjectFixture} from 'sentry-fixture/project';
import {RepositoryFixture} from 'sentry-fixture/repository';
import {TeamFixture} from 'sentry-fixture/team';

import {
  act,
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {TrackingContextProvider} from '@sentry/scraps/trackingContext';

import type {RequestOptions} from 'sentry/api';
import {MessagingIntegrationAnalyticsView} from 'sentry/components/messagingIntegrations/setupMessagingIntegrationButton';
import type {AgenticProgressRun} from 'sentry/components/onboarding/agenticProgress/types';
import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import type {ProjectDetailsFormState} from 'sentry/components/onboarding/scm/scmProjectDetailsTypes';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {TeamStore} from 'sentry/stores/teamStore';
import type {OnboardingSelectedSDK} from 'sentry/types/onboarding';
import type {PlatformKey} from 'sentry/types/platform';
import * as analytics from 'sentry/utils/analytics';
import * as integrationUtil from 'sentry/utils/integrationUtil';
import {RouteAnalyticsContext} from 'sentry/views/routeAnalyticsContextProvider';

import {FROM_PROJECT_CREATION_STATE} from './gettingStartedLocationState';
import {DEFAULT_ISSUE_ALERT_OPTIONS_VALUES} from './issueAlertOptions';
import {PlatformDocHeader} from './platformDocHeader';
import {ScmCreateProject} from './scmCreateProject';

// Mock the virtualizer so the platform-features manual-picker Select renders.
jest.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: jest.fn(({count}) => ({
    getVirtualItems: () =>
      Array.from({length: count}, (_, i) => ({
        key: i,
        index: i,
        start: i * 36,
        size: 36,
      })),
    getTotalSize: () => count * 36,
    measure: jest.fn(),
    measureElement: jest.fn(),
    scrollToIndex: jest.fn(),
  })),
}));

jest.mock('sentry/data/platforms', () => {
  const actual = jest.requireActual('sentry/data/platforms');
  return {
    ...actual,
    platforms: actual.platforms.filter((p: {id: string}) =>
      ['python', 'javascript', 'python-django', 'javascript-react'].includes(p.id)
    ),
  };
});

const WIZARD_KEY = 'project-creation-wizard';
const CREATED_PROJECT_ID = 'created-1';
let restoreClipboard: (() => void) | undefined;

function mockClipboard() {
  const write = jest.fn().mockResolvedValue(undefined);
  class TestClipboardItem {
    constructor(public data: Record<string, Promise<Blob>>) {}
  }
  Object.assign(globalThis, {ClipboardItem: TestClipboardItem});
  Object.assign(navigator, {clipboard: {write}});

  restoreClipboard = () => {
    Reflect.deleteProperty(navigator, 'clipboard');
    Reflect.deleteProperty(globalThis, 'ClipboardItem');
  };
}

const pythonPlatform: OnboardingSelectedSDK = {
  key: 'python',
  name: 'Python',
  language: 'python',
  type: 'language',
  link: 'https://docs.sentry.io/platforms/python/',
  category: 'popular',
};

describe('ScmCreateProject', () => {
  const organization = OrganizationFixture();
  const adminTeam = TeamFixture({slug: 'admin-team', access: ['team:admin']});
  const selectedTeam = TeamFixture({
    id: '2',
    slug: 'selected-team',
    access: ['team:admin'],
  });
  const githubIntegration = OrganizationIntegrationsFixture({
    id: '1',
    name: 'getsentry',
    status: 'active',
    organizationIntegrationStatus: 'active',
    provider: {
      key: 'github',
      slug: 'github',
      name: 'GitHub',
      canAdd: true,
      canDisable: false,
      features: ['commits'],
      aspects: {},
    },
  });
  const githubRepository = RepositoryFixture({
    id: 'repository-1',
    externalId: '1',
    name: 'getsentry/sentry',
    externalSlug: 'getsentry/sentry',
    integrationId: githubIntegration.id,
    provider: {id: 'integrations:github', name: 'GitHub'},
  });
  const slackIntegration = OrganizationIntegrationsFixture({
    id: 'slack-integration-id',
    name: 'Sentry Workspace',
    provider: {
      key: 'slack',
      slug: 'slack',
      name: 'Slack',
      canAdd: true,
      canDisable: false,
      features: [],
      aspects: {},
    },
  });

  // Seed a persisted wizard for a project created in this session.
  function persistWizardSession(overrides: Partial<Record<string, unknown>> = {}) {
    window.sessionStorage.setItem(
      WIZARD_KEY,
      JSON.stringify({
        selectedPlatform: pythonPlatform,
        createdProjectId: CREATED_PROJECT_ID,
        ...overrides,
      })
    );
  }

  // A return from getting-started for the created project: referrer + matching id.
  const returningRouterConfig = {
    location: {
      pathname: '/organizations/org-slug/projects/new/',
      query: {referrer: 'getting-started', project: CREATED_PROJECT_ID},
    },
  };

  function mockProjectCreation(projectSlug: string, platform: PlatformKey) {
    const project = ProjectFixture({
      id: `${projectSlug}-id`,
      slug: projectSlug,
      name: projectSlug,
      platform,
    });
    const createRequest = MockApiClient.addMockResponse({
      url: `/teams/${organization.slug}/${adminTeam.slug}/projects/`,
      method: 'POST',
      body: project,
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/`,
      body: organization,
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/projects/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/teams/`,
      body: [adminTeam],
    });
    return {createRequest, project};
  }

  function mockExistingGithubRepository(repositories = [githubRepository]) {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      body: [githubIntegration],
      match: [MockApiClient.matchQuery({integrationType: 'source_code_management'})],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/${githubIntegration.id}/repos/`,
      body: {
        repos: repositories.map(repository => ({
          externalId: repository.externalId,
          identifier: repository.externalSlug,
          name: repository.name.split('/').pop(),
          isInstalled: true,
        })),
      },
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/repos/`,
      body: repositories,
    });
    for (const repository of repositories) {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/repos/${repository.id}/platforms/`,
        body: {platforms: [DetectedPlatformFixture({platform: 'python'})]},
      });
    }
    return MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/python/repo/`,
      method: 'POST',
      body: {},
    });
  }

  function mockSlackMessagingIntegration() {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      body: [slackIntegration],
      match: [MockApiClient.matchQuery({integrationType: 'messaging'})],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/${slackIntegration.id}/channels/`,
      body: {results: [{id: 'C123', name: 'alerts', display: '#alerts', type: 'text'}]},
    });
  }

  beforeEach(() => {
    TeamStore.reset();
    TeamStore.loadInitialData([adminTeam]);
    ProjectsStore.loadInitialData([]);

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/config/integrations/`,
      body: {providers: []},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/user-teams/`,
      body: [adminTeam],
    });
  });

  afterEach(() => {
    restoreClipboard?.();
    restoreClipboard = undefined;
    MockApiClient.clearMockResponses();
    window.sessionStorage.clear();
    jest.clearAllMocks();
  });

  function renderScmWithOriginQuery(query: Record<string, string> = {}) {
    const routeAnalytics = {
      previousUrl: '',
      setDisableRouteAnalytics: jest.fn(),
      setEventNames: jest.fn(),
      setOrganization: jest.fn(),
      setRouteAnalyticsParams: jest.fn(),
    };

    render(
      <RouteAnalyticsContext value={routeAnalytics}>
        <ScmCreateProject />
      </RouteAnalyticsContext>,
      {
        organization,
        initialRouterConfig: {
          location: {pathname: '/organizations/org-slug/projects/new/', query},
        },
      }
    );

    return {routeAnalytics};
  }

  it('sets page-view origin to org_creation from the org-create seed param', () => {
    const {routeAnalytics} = renderScmWithOriginQuery({
      projectCreationOrigin: 'org_creation',
    });

    expect(routeAnalytics.setEventNames).toHaveBeenCalledWith(
      'project_creation_page.viewed',
      'Project Create: Creation page viewed'
    );
    expect(routeAnalytics.setRouteAnalyticsParams).toHaveBeenCalledWith({
      variant: 'scm',
      origin: 'org_creation',
    });
  });

  it('keeps org_creation origin sticky after getting-started autofill return', () => {
    window.sessionStorage.setItem('project-creation-origin:org-slug', 'org_creation');

    const {routeAnalytics} = renderScmWithOriginQuery({
      referrer: 'getting-started',
      project: CREATED_PROJECT_ID,
    });
    expect(routeAnalytics.setRouteAnalyticsParams).toHaveBeenCalledWith({
      variant: 'scm',
      origin: 'org_creation',
    });
  });

  it('defaults page-view origin to existing_org without a seed', () => {
    const {routeAnalytics} = renderScmWithOriginQuery();

    expect(routeAnalytics.setRouteAnalyticsParams).toHaveBeenCalledWith({
      variant: 'scm',
      origin: 'existing_org',
    });
  });

  it('does not treat getting-started referrer alone as org creation', () => {
    const {routeAnalytics} = renderScmWithOriginQuery({
      referrer: 'getting-started',
      project: CREATED_PROJECT_ID,
    });

    expect(routeAnalytics.setRouteAnalyticsParams).toHaveBeenCalledWith({
      variant: 'scm',
      origin: 'existing_org',
    });
  });

  it('shows all steps with the Create CTA disabled on a fresh visit', async () => {
    render(<ScmCreateProject />, {organization});

    // All sections render up front (no progressive disclosure): the repository,
    // platform, and project-details sections are all present at once.
    expect(await screen.findByRole('heading', {name: 'Repository'})).toBeInTheDocument();
    expect(screen.getByRole('heading', {name: 'Platform'})).toBeInTheDocument();
    expect(screen.getByRole('textbox', {name: 'Project name'})).toBeInTheDocument();

    // Nothing is filled in yet, so the primary action stays disabled.
    expect(screen.getByRole('button', {name: 'Create project'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });

  it('hides the repository section for members without a connected integration', async () => {
    const integrationsRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      body: [],
    });
    const memberOrganization = OrganizationFixture({
      access: ['org:read', 'project:read', 'team:read'],
      allowMemberProjectCreation: true,
    });
    render(<ScmCreateProject />, {organization: memberOrganization});

    expect(await screen.findByRole('heading', {name: 'Platform'})).toBeInTheDocument();
    // Wait for the integrations fetch so the section's absence reflects the
    // settled empty result, not the pending state.
    await waitFor(() => expect(integrationsRequest).toHaveBeenCalled());
    expect(screen.queryByRole('heading', {name: 'Repository'})).not.toBeInTheDocument();
  });

  it('keeps the repository section for members when an integration is connected', async () => {
    mockExistingGithubRepository();
    const memberOrganization = OrganizationFixture({
      access: ['org:read', 'project:read', 'team:read'],
      allowMemberProjectCreation: true,
    });
    render(<ScmCreateProject />, {organization: memberOrganization});

    expect(await screen.findByRole('heading', {name: 'Repository'})).toBeInTheDocument();
    expect(await screen.findByText('Search repositories')).toBeInTheDocument();
  });

  it('shows a tooltip on the disabled Create CTA while the platform is missing', async () => {
    render(<ScmCreateProject />, {organization});

    const createButton = await screen.findByRole('button', {name: 'Create project'});
    expect(createButton).toHaveAttribute('aria-disabled', 'true');

    // Keyboard focus alone must reach the tooltip that says what is missing.
    act(() => createButton.focus());
    expect(await screen.findByText('Please select a platform')).toBeInTheDocument();
  });

  it('shows the project name error on submit instead of creating', async () => {
    const {createRequest} = mockProjectCreation('python-django', 'python-django');

    render(<ScmCreateProject />, {organization});

    await userEvent.click(await screen.findByText('Search'));
    await userEvent.keyboard('Django');
    await userEvent.click(await screen.findByRole('option', {name: 'Django'}));
    await userEvent.clear(screen.getByRole('textbox', {name: 'Project name'}));
    await userEvent.click(screen.getByRole('button', {name: 'Create project'}));

    expect(await screen.findByText('Please provide a project name')).toBeInTheDocument();
    expect(screen.getByRole('textbox', {name: 'Project name'})).toHaveAttribute(
      'aria-invalid',
      'true'
    );
    expect(createRequest).not.toHaveBeenCalled();
  });

  it('opens the alert section and shows the channel error when integration alerts have no channel', async () => {
    mockSlackMessagingIntegration();
    const {createRequest} = mockProjectCreation('python-django', 'python-django');

    render(<ScmCreateProject />, {organization});

    await userEvent.click(await screen.findByText('Search'));
    await userEvent.keyboard('Django');
    await userEvent.click(await screen.findByRole('option', {name: 'Django'}));
    await userEvent.click(screen.getByRole('button', {name: 'Alert frequency'}));
    await userEvent.click(
      await screen.findByRole('checkbox', {
        name: 'Integration (Slack, Discord, MS Teams, etc.)',
      })
    );
    // Collapse the section again, so the error has to open it.
    await userEvent.click(screen.getByRole('button', {name: 'Alert frequency'}));
    await waitFor(() =>
      expect(screen.queryByLabelText('channel')).not.toBeInTheDocument()
    );

    await userEvent.click(screen.getByRole('button', {name: 'Create project'}));

    expect(await screen.findByLabelText('channel')).toBeInTheDocument();
    expect(
      await screen.findByText(
        'Please provide an integration channel for alert notifications'
      )
    ).toBeInTheDocument();

    // The user can still collapse it, and the next failed submit reopens it.
    await userEvent.click(screen.getByRole('button', {name: 'Alert frequency'}));
    await waitFor(() =>
      expect(screen.queryByLabelText('channel')).not.toBeInTheDocument()
    );
    await userEvent.click(screen.getByRole('button', {name: 'Create project'}));
    expect(await screen.findByLabelText('channel')).toBeInTheDocument();
    expect(createRequest).not.toHaveBeenCalled();
  });

  it('updates the default name and preserves edited project details', async () => {
    TeamStore.loadInitialData([adminTeam, selectedTeam]);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/user-teams/`,
      body: [adminTeam, selectedTeam],
    });
    render(<ScmCreateProject />, {organization});

    // Framework SDKs commit straight from the picker; a base language (plain
    // Python) would detour through the framework-suggestion modal.
    await userEvent.click(await screen.findByText('Search'));
    await userEvent.keyboard('Django');
    await userEvent.click(await screen.findByRole('option', {name: 'Django'}));

    const projectName = screen.getByPlaceholderText('project-name');
    expect(projectName).toHaveValue('python-django');
    await userEvent.type(screen.getByLabelText('Team'), '{keyDown}');
    await userEvent.click(await screen.findByText('#selected-team'));

    await userEvent.click(screen.getByText('Django'));
    await userEvent.keyboard('React');
    await userEvent.click(await screen.findByRole('option', {name: 'React'}));

    // The name was never touched, so it re-derives from the new platform
    // while the team selection survives.
    expect(projectName).toHaveValue('javascript-react');
    expect(screen.getByText('#selected-team')).toBeInTheDocument();

    await userEvent.clear(projectName);
    await userEvent.type(projectName, 'my-app');

    await userEvent.click(screen.getByText('React'));
    await userEvent.keyboard('Django');
    await userEvent.click(await screen.findByRole('option', {name: 'Django'}));

    // The manual name survives the switch back to Django, where a reset would
    // have re-derived 'python-django'.
    expect(projectName).toHaveValue('my-app');
    expect(screen.getByText('#selected-team')).toBeInTheDocument();
  });

  it('drops a persisted wizard on a fresh visit (no return from getting-started)', async () => {
    persistWizardSession({projectDetailsForm: {projectName: 'my-restored-name'}});

    // No referrer/project query: not a return, so the persisted state is dropped.
    render(<ScmCreateProject />, {organization});

    await screen.findByRole('button', {name: 'Create project'});
    // The restored name is not applied; the field falls back to its default.
    expect(screen.queryByDisplayValue('my-restored-name')).not.toBeInTheDocument();
  });

  it('restores the wizard on a valid return from getting-started', async () => {
    const projectDetailsForm: ProjectDetailsFormState = {
      projectName: 'my-restored-name',
      teamSlug: adminTeam.slug,
    };
    persistWizardSession({projectDetailsForm});

    render(<ScmCreateProject />, {
      organization,
      initialRouterConfig: returningRouterConfig,
    });

    expect(await screen.findByRole('textbox', {name: 'Project name'})).toHaveValue(
      'my-restored-name'
    );
  });

  it('re-derives a restored untouched name on a platform change', async () => {
    // A completed session stores the resolved name with the manual-edit flag;
    // false marks it as platform-derived, so it must follow a new platform
    // instead of sticking to the old default (the explicit-name fallback alone
    // would wrongly preserve it).
    persistWizardSession({
      projectDetailsForm: {
        projectName: 'python',
        teamSlug: adminTeam.slug,
        wasNameManuallyModified: false,
      },
    });
    renderGlobalModal();
    render(<ScmCreateProject />, {
      organization,
      initialRouterConfig: returningRouterConfig,
    });

    const projectName = await screen.findByPlaceholderText('project-name');
    expect(projectName).toHaveValue('python');

    await userEvent.click(screen.getByText('Python'));
    await userEvent.keyboard('JavaScript');
    await userEvent.click(
      await screen.findByRole('option', {name: 'Browser JavaScript'})
    );
    await userEvent.click(await screen.findByRole('button', {name: 'Configure SDK'}));

    expect(projectName).toHaveValue('javascript');
    expect(screen.getByText(`#${adminTeam.slug}`)).toBeInTheDocument();
  });

  it('restores the wizard when the return params arrive after mount', async () => {
    const projectDetailsForm: ProjectDetailsFormState = {
      projectName: 'my-restored-name',
      teamSlug: adminTeam.slug,
    };
    persistWizardSession({projectDetailsForm});

    // The back nav from getting-started can land here bare before its replace
    // navigation appends the referrer/project params (see ScmCreateProject).
    const {router} = render(<ScmCreateProject />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/organizations/org-slug/projects/new/'},
      },
    });

    await screen.findByRole('button', {name: 'Create project'});
    // Not a return yet, so the persisted form is not restored.
    expect(screen.queryByDisplayValue('my-restored-name')).not.toBeInTheDocument();

    router.navigate(
      `/organizations/org-slug/projects/new/?referrer=getting-started&project=${CREATED_PROJECT_ID}`,
      {replace: true}
    );

    // The late-arriving params remount the wizard and restore the form.
    expect(await screen.findByDisplayValue('my-restored-name')).toBeInTheDocument();
  });

  it('navigates to the new project getting-started on creation', async () => {
    persistWizardSession();

    const createRequest = MockApiClient.addMockResponse({
      url: `/teams/${organization.slug}/${adminTeam.slug}/projects/`,
      method: 'POST',
      body: ProjectFixture({slug: 'python', name: 'python'}),
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/`,
      body: organization,
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/projects/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/teams/`,
      body: [adminTeam],
    });

    const {router} = render(<ScmCreateProject />, {
      organization,
      initialRouterConfig: returningRouterConfig,
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Create project'}));

    await waitFor(() => {
      expect(createRequest).toHaveBeenCalled();
    });
    await waitFor(() => {
      expect(router.location.pathname).toContain('/python/getting-started/');
    });
    expect(router.location.query.projectCreationVariant).toBe('scm');
  });

  it('creates the project on Enter in the project name field', async () => {
    persistWizardSession();
    const {createRequest} = mockProjectCreation('python', 'python');

    render(<ScmCreateProject />, {
      organization,
      initialRouterConfig: returningRouterConfig,
    });

    await userEvent.type(
      await screen.findByRole('textbox', {name: 'Project name'}),
      '{Enter}'
    );

    await waitFor(() => {
      expect(createRequest).toHaveBeenCalled();
    });
  });

  it('forwards the selected products to getting-started as the product query', async () => {
    persistWizardSession({
      selectedFeatures: [
        ProductSolution.PERFORMANCE_MONITORING,
        ProductSolution.SESSION_REPLAY,
      ],
    });

    MockApiClient.addMockResponse({
      url: `/teams/${organization.slug}/${adminTeam.slug}/projects/`,
      method: 'POST',
      body: ProjectFixture({slug: 'python', name: 'python'}),
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/`,
      body: organization,
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/projects/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/teams/`,
      body: [adminTeam],
    });

    const {router} = render(<ScmCreateProject />, {
      organization,
      initialRouterConfig: returningRouterConfig,
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Create project'}));

    await waitFor(() => {
      expect(router.location.pathname).toContain('/python/getting-started/');
    });
    // The upfront product selection seeds the setup docs via the product query.
    expect(router.location.query.product).toEqual([
      ProductSolution.PERFORMANCE_MONITORING,
      ProductSolution.SESSION_REPLAY,
    ]);
    expect(router.location.query.projectCreationVariant).toBe('scm');
  });

  it('forwards synced-back product selection to getting-started on the next project creation', async () => {
    // Simulate a round-trip: getting-started already patched selectedFeatures in
    // the session via useScmCreateProjectProductSync. On return, the wizard reads
    // the updated selection from session and forwards it to getting-started again.
    persistWizardSession({
      selectedFeatures: [
        ProductSolution.PERFORMANCE_MONITORING,
        ProductSolution.SESSION_REPLAY,
      ],
      projectDetailsForm: {projectName: 'my-project', teamSlug: adminTeam.slug},
    });

    MockApiClient.addMockResponse({
      url: `/teams/${organization.slug}/${adminTeam.slug}/projects/`,
      method: 'POST',
      body: ProjectFixture({slug: 'python', name: 'python'}),
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/`,
      body: organization,
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/projects/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/teams/`,
      body: [adminTeam],
    });

    const {router} = render(<ScmCreateProject />, {
      organization,
      initialRouterConfig: returningRouterConfig,
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Create project'}));

    await waitFor(() => {
      expect(router.location.pathname).toContain('/python/getting-started/');
    });
    // The synced-back selection is forwarded through the product query, closing
    // the round-trip.
    expect(router.location.query.product).toEqual([
      ProductSolution.PERFORMANCE_MONITORING,
      ProductSolution.SESSION_REPLAY,
    ]);
  });

  it('reuses the existing project on an unchanged return instead of duplicating', async () => {
    ProjectsStore.loadInitialData([
      ProjectFixture({slug: 'python', name: 'python', platform: 'python'}),
    ]);
    persistWizardSession({
      createdProjectSlug: 'python',
      projectDetailsForm: {
        projectName: 'python',
        teamSlug: adminTeam.slug,
        alertRuleConfig: DEFAULT_ISSUE_ALERT_OPTIONS_VALUES,
      },
    });

    const createRequest = MockApiClient.addMockResponse({
      url: `/teams/${organization.slug}/${adminTeam.slug}/projects/`,
      method: 'POST',
      body: ProjectFixture({slug: 'python', name: 'python'}),
    });

    const {router} = render(<ScmCreateProject />, {
      organization,
      initialRouterConfig: returningRouterConfig,
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Create project'}));

    await waitFor(() => {
      expect(router.location.pathname).toContain('/python/getting-started/');
    });
    expect(createRequest).not.toHaveBeenCalled();
    expect(
      JSON.parse(window.sessionStorage.getItem(WIZARD_KEY)!).projectDetailsForm
        .wasNameManuallyModified
    ).toBe(true);
  });

  it('creates from fresh manual selections and persists the completed state', async () => {
    const {createRequest, project} = mockProjectCreation('fresh-project', 'python');
    renderGlobalModal();
    const {router} = render(<ScmCreateProject />, {organization});

    await userEvent.click(await screen.findByText('Search'));
    await userEvent.keyboard('Python');
    await userEvent.click(await screen.findByRole('option', {name: 'Python'}));
    await userEvent.click(await screen.findByRole('button', {name: 'Configure SDK'}));

    const projectName = await screen.findByPlaceholderText('project-name');
    await waitFor(() => expect(projectName).toHaveValue('python'));
    const tracing = screen.getByRole('checkbox', {name: /Tracing/});
    await userEvent.click(tracing);
    expect(tracing).toBeChecked();
    await userEvent.clear(projectName);
    await userEvent.type(projectName, project.slug);

    await userEvent.click(screen.getByRole('button', {name: 'Create project'}));

    await waitFor(() => {
      expect(createRequest).toHaveBeenCalledWith(
        `/teams/${organization.slug}/${adminTeam.slug}/projects/`,
        expect.objectContaining({
          data: expect.objectContaining({name: project.slug, platform: project.platform}),
        })
      );
    });
    await waitFor(() => {
      expect(router.location.pathname).toContain(`/${project.slug}/getting-started/`);
    });
    expect(router.location.query.product).toEqual([
      ProductSolution.ERROR_MONITORING,
      ProductSolution.PERFORMANCE_MONITORING,
    ]);

    const savedState = JSON.parse(window.sessionStorage.getItem(WIZARD_KEY)!);
    expect(savedState).toEqual(
      expect.objectContaining({
        selectedPlatform: expect.objectContaining({key: 'python'}),
        selectedFeatures: [
          ProductSolution.ERROR_MONITORING,
          ProductSolution.PERFORMANCE_MONITORING,
        ],
        projectDetailsForm: expect.objectContaining({
          projectName: project.slug,
          teamSlug: adminTeam.slug,
        }),
        createdProjectId: project.id,
        createdProjectSlug: project.slug,
      })
    );
    expect(savedState).not.toHaveProperty('selectedRepository');
  });

  it('creates a project with the default high-priority alert workflow', async () => {
    mockSlackMessagingIntegration();

    const {createRequest, project} = mockProjectCreation(
      'python-django',
      'python-django'
    );
    const detector = IssueStreamDetectorFixture({
      id: 'detector-id',
      projectId: project.id,
    });
    const detectorRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/detectors/`,
      body: [detector],
    });
    const workflowRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      method: 'POST',
      body: AutomationFixture({id: 'workflow-id'}),
    });

    render(<ScmCreateProject />, {organization});

    await userEvent.click(await screen.findByText('Search'));
    await userEvent.keyboard('Django');
    await userEvent.click(await screen.findByRole('option', {name: 'Django'}));

    await userEvent.click(screen.getByRole('button', {name: 'Alert frequency'}));
    expect(screen.getByRole('radio', {name: /High priority issues/})).toBeChecked();
    await userEvent.click(
      await screen.findByRole('checkbox', {
        name: 'Integration (Slack, Discord, MS Teams, etc.)',
      })
    );
    await selectEvent.select(await screen.findByLabelText('channel'), '#alerts');
    await userEvent.click(screen.getByRole('button', {name: 'Create project'}));

    await waitFor(() => {
      expect(createRequest).toHaveBeenCalledWith(
        `/teams/${organization.slug}/${adminTeam.slug}/projects/`,
        expect.objectContaining({
          method: 'POST',
          data: {
            platform: project.platform,
            name: project.name,
            default_rules: false,
            origin: 'ui',
          },
        })
      );
    });
    await waitFor(() => {
      expect(detectorRequest).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/detectors/`,
        expect.objectContaining({
          query: expect.objectContaining({
            project: [Number(project.id)],
            query: 'type:issue_stream',
          }),
        })
      );
    });
    await waitFor(() => {
      expect(workflowRequest).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/workflows/`,
        expect.objectContaining({
          method: 'POST',
          data: {
            name: 'Send a notification for high priority issues',
            enabled: true,
            environment: null,
            config: {frequency: 0},
            detectorIds: [detector.id],
            triggers: {
              logicType: 'any-short',
              conditions: [
                {
                  type: 'new_high_priority_issue',
                  comparison: true,
                  conditionResult: true,
                },
                {
                  type: 'existing_high_priority_issue',
                  comparison: true,
                  conditionResult: true,
                },
              ],
            },
            actionFilters: [
              {
                logicType: 'all',
                conditions: [],
                actions: [
                  {
                    type: 'email',
                    config: {
                      targetType: 'issue_owners',
                      targetIdentifier: null,
                      targetDisplay: null,
                    },
                    data: {fallthrough_type: 'ActiveMembers'},
                    status: 'active',
                  },
                  {
                    type: 'slack',
                    integrationId: slackIntegration.id,
                    config: {
                      targetType: 'specific',
                      targetIdentifier: 'C123',
                      targetDisplay: '#alerts',
                    },
                    data: {},
                    status: 'active',
                  },
                ],
              },
            ],
            type: 'alert',
          },
        })
      );
    });
  });

  it('rolls back the project when Slack workflow creation fails', async () => {
    mockSlackMessagingIntegration();

    const {project} = mockProjectCreation('python-django', 'python-django');
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/detectors/`,
      body: [IssueStreamDetectorFixture({projectId: project.id})],
    });
    const workflowRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      method: 'POST',
      statusCode: 400,
      body: {detail: 'Failed to create Slack workflow'},
      match: [
        (_url, options) =>
          options.data?.actionFilters?.[0]?.actions?.some(
            (action: {type?: string}) => action.type === 'slack'
          ),
      ],
    });
    const projectDeletionRequest = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/`,
      method: 'DELETE',
    });

    render(<ScmCreateProject />, {organization});

    await userEvent.click(await screen.findByText('Search'));
    await userEvent.keyboard('Django');
    await userEvent.click(await screen.findByRole('option', {name: 'Django'}));
    await userEvent.click(screen.getByRole('button', {name: 'Alert frequency'}));
    await userEvent.click(
      await screen.findByRole('checkbox', {
        name: 'Integration (Slack, Discord, MS Teams, etc.)',
      })
    );
    await selectEvent.select(await screen.findByLabelText('channel'), '#alerts');
    await userEvent.click(screen.getByRole('button', {name: 'Create project'}));

    await waitFor(() => expect(workflowRequest).toHaveBeenCalledTimes(1));
    await waitFor(() => {
      expect(projectDeletionRequest).toHaveBeenCalledWith(
        `/projects/${organization.slug}/${project.slug}/`,
        expect.objectContaining({method: 'DELETE', data: {origin: 'getting_started'}})
      );
    });
  });

  it('uses default_rules when the messaging integration is not selected', async () => {
    mockSlackMessagingIntegration();
    const {createRequest, project} = mockProjectCreation(
      'python-django',
      'python-django'
    );
    const detectorRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/detectors/`,
      body: [IssueStreamDetectorFixture({projectId: project.id})],
    });
    const workflowRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      method: 'POST',
      body: AutomationFixture(),
    });

    render(<ScmCreateProject />, {organization});

    await userEvent.click(await screen.findByText('Search'));
    await userEvent.keyboard('Django');
    await userEvent.click(await screen.findByRole('option', {name: 'Django'}));

    await userEvent.click(screen.getByRole('button', {name: 'Alert frequency'}));
    expect(screen.getByRole('radio', {name: /High priority issues/})).toBeChecked();
    expect(
      await screen.findByRole('checkbox', {
        name: 'Integration (Slack, Discord, MS Teams, etc.)',
      })
    ).not.toBeChecked();

    await userEvent.click(screen.getByRole('button', {name: 'Create project'}));

    await waitFor(() => {
      expect(createRequest).toHaveBeenCalledWith(
        `/teams/${organization.slug}/${adminTeam.slug}/projects/`,
        expect.objectContaining({
          method: 'POST',
          data: {
            platform: project.platform,
            name: project.name,
            default_rules: true,
            origin: 'ui',
          },
        })
      );
    });
    expect(detectorRequest).not.toHaveBeenCalled();
    expect(workflowRequest).not.toHaveBeenCalled();
  });

  it('creates a project with a custom occurrence alert using a five-minute interval', async () => {
    const {createRequest, project} = mockProjectCreation(
      'python-django',
      'python-django'
    );
    const detector = IssueStreamDetectorFixture({
      id: 'detector-id',
      projectId: project.id,
    });
    const detectorRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/detectors/`,
      body: [detector],
    });
    const workflowRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      method: 'POST',
      body: AutomationFixture({id: 'custom-workflow-id'}),
    });
    render(<ScmCreateProject />, {organization});

    await userEvent.click(await screen.findByText('Search'));
    await userEvent.keyboard('Django');
    await userEvent.click(await screen.findByRole('option', {name: 'Django'}));

    await userEvent.click(screen.getByRole('button', {name: 'Alert frequency'}));
    await userEvent.click(screen.getByRole('radio', {name: 'Custom threshold'}));
    await userEvent.click(screen.getByRole('button', {name: 'Create project'}));

    await waitFor(() => {
      expect(createRequest).toHaveBeenCalledWith(
        `/teams/${organization.slug}/${adminTeam.slug}/projects/`,
        expect.objectContaining({
          data: expect.objectContaining({
            default_rules: false,
            name: project.name,
            platform: project.platform,
          }),
        })
      );
    });
    await waitFor(() => {
      expect(detectorRequest).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/detectors/`,
        expect.objectContaining({
          query: expect.objectContaining({
            project: [Number(project.id)],
            query: 'type:issue_stream',
          }),
        })
      );
    });
    await waitFor(() => {
      expect(workflowRequest).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/workflows/`,
        expect.objectContaining({
          method: 'POST',
          data: {
            name: project.name,
            enabled: true,
            environment: null,
            config: {frequency: 1440},
            detectorIds: [detector.id],
            triggers: {logicType: 'any-short', conditions: []},
            actionFilters: [
              {
                logicType: 'all',
                conditions: [
                  {
                    type: 'event_frequency_count',
                    comparison: {interval: '5m', value: 10},
                    conditionResult: true,
                  },
                ],
                actions: [
                  {
                    type: 'email',
                    config: {
                      targetType: 'issue_owners',
                      targetIdentifier: null,
                      targetDisplay: null,
                    },
                    data: {fallthrough_type: 'ActiveMembers'},
                    status: 'active',
                  },
                ],
              },
            ],
            type: 'alert',
          },
        })
      );
    });
  });

  it('creates from an existing integration and detected repository platform', async () => {
    mockExistingGithubRepository();
    const {createRequest, project} = mockProjectCreation('sentry', 'python');
    const repoLinkRequest = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/repo/`,
      method: 'POST',
      body: {},
    });
    const {router} = render(<ScmCreateProject />, {organization});

    expect(await screen.findByRole('button', {name: /getsentry/})).toBeInTheDocument();
    await userEvent.click(screen.getByText('Search repositories'));
    await userEvent.keyboard('sentry');
    await userEvent.click(await screen.findByRole('option', {name: 'sentry'}));

    expect(await screen.findByRole('radio', {name: 'Python'})).toBeChecked();
    await waitFor(() => {
      expect(screen.getByPlaceholderText('project-name')).toHaveValue('sentry');
    });
    expect(screen.getByRole('button', {name: 'Create project'})).toHaveAttribute(
      'aria-disabled',
      'false'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Create project'}));

    await waitFor(() => {
      expect(createRequest).toHaveBeenCalledWith(
        `/teams/${organization.slug}/${adminTeam.slug}/projects/`,
        expect.objectContaining({
          data: expect.objectContaining({name: project.slug, platform: project.platform}),
        })
      );
    });
    await waitFor(() => {
      expect(repoLinkRequest).toHaveBeenCalledWith(
        `/projects/${organization.slug}/${project.slug}/repo/`,
        expect.objectContaining({
          method: 'POST',
          data: {repositoryId: githubRepository.id},
        })
      );
    });
    await waitFor(() => {
      expect(router.location.pathname).toContain(`/${project.slug}/getting-started/`);
    });
    expect(JSON.parse(window.sessionStorage.getItem(WIZARD_KEY)!)).toEqual(
      expect.objectContaining({
        selectedRepository: expect.objectContaining({id: githubRepository.id}),
        selectedPlatform: expect.objectContaining({key: 'python'}),
        projectDetailsForm: expect.objectContaining({
          projectName: project.slug,
          teamSlug: adminTeam.slug,
        }),
      })
    );
  });

  it('clears repository-derived state when the selected repository is removed', async () => {
    mockExistingGithubRepository();
    renderGlobalModal();
    render(<ScmCreateProject />, {organization});

    await userEvent.click(await screen.findByText('Search repositories'));
    await userEvent.keyboard('sentry');
    await userEvent.click(await screen.findByRole('option', {name: 'sentry'}));

    expect(await screen.findByRole('radio', {name: 'Python'})).toBeChecked();
    await waitFor(() => {
      expect(screen.getByPlaceholderText('project-name')).toHaveValue('sentry');
    });
    expect(screen.getByRole('button', {name: 'Create project'})).toHaveAttribute(
      'aria-disabled',
      'false'
    );
    const tracing = await screen.findByRole('checkbox', {name: /Tracing/});
    await userEvent.click(tracing);
    expect(tracing).toBeChecked();

    await userEvent.click(screen.getByText('sentry'));
    await userEvent.keyboard('{Backspace}');

    expect(await screen.findByText('Search')).toBeInTheDocument();
    expect(screen.queryByRole('radio', {name: 'Python'})).not.toBeInTheDocument();
    expect(screen.getByPlaceholderText('project-name')).toHaveValue('');
    expect(screen.getByRole('button', {name: 'Create project'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    await userEvent.click(screen.getByText('Search'));
    await userEvent.keyboard('Python');
    await userEvent.click(await screen.findByRole('option', {name: 'Python'}));
    await userEvent.click(await screen.findByRole('button', {name: 'Configure SDK'}));

    expect(await screen.findByRole('checkbox', {name: /Tracing/})).not.toBeChecked();
  });

  it('creates a new project when the repository changes on a return', async () => {
    const relayRepository = RepositoryFixture({
      id: 'repository-2',
      externalId: '2',
      name: 'getsentry/relay',
      externalSlug: 'getsentry/relay',
      integrationId: githubIntegration.id,
      provider: {id: 'integrations:github', name: 'GitHub'},
    });
    ProjectsStore.loadInitialData([
      ProjectFixture({slug: 'python', name: 'python', platform: 'python'}),
    ]);
    persistWizardSession({
      createdProjectSlug: 'python',
      selectedIntegration: githubIntegration,
      selectedRepository: githubRepository,
      projectDetailsForm: {
        projectName: 'python',
        teamSlug: adminTeam.slug,
        alertRuleConfig: DEFAULT_ISSUE_ALERT_OPTIONS_VALUES,
      },
    });
    mockExistingGithubRepository([githubRepository, relayRepository]);
    const {createRequest, project} = mockProjectCreation('python-relay', 'python');
    const repoLinkRequest = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/repo/`,
      method: 'POST',
      body: {},
    });

    render(<ScmCreateProject />, {
      organization,
      initialRouterConfig: returningRouterConfig,
    });

    await userEvent.click(await screen.findByText('sentry'));
    await userEvent.keyboard('relay');
    await userEvent.click(await screen.findByRole('option', {name: 'relay'}));

    expect(await screen.findByRole('radio', {name: 'Python'})).toBeChecked();
    await waitFor(() => {
      expect(screen.getByPlaceholderText('project-name')).toHaveValue('relay');
    });
    await userEvent.click(screen.getByRole('button', {name: 'Create project'}));

    await waitFor(() => {
      expect(repoLinkRequest).toHaveBeenCalledWith(
        `/projects/${organization.slug}/${project.slug}/repo/`,
        expect.objectContaining({data: {repositoryId: relayRepository.id}})
      );
    });
    expect(createRequest).toHaveBeenCalled();
  });
  describe('project details', () => {
    const otherSlackIntegration = OrganizationIntegrationsFixture({
      id: 'other-slack-integration-id',
      name: 'Other Workspace',
      provider: slackIntegration.provider,
    });
    const discordIntegration = OrganizationIntegrationsFixture({
      id: 'discord-integration-id',
      name: 'Sentry Server',
      provider: {...slackIntegration.provider, key: 'discord', slug: 'discord'},
    });

    afterEach(() => {
      jest.restoreAllMocks();
    });

    async function selectDjango() {
      await userEvent.click(await screen.findByText('Search'));
      await userEvent.keyboard('Django');
      await userEvent.click(await screen.findByRole('option', {name: 'Django'}));
    }

    async function openAlertFrequency() {
      await userEvent.click(await screen.findByRole('button', {name: 'Alert frequency'}));
    }

    // Two Slack workspaces and a Discord server, each with one channel.
    function mockMessagingIntegrations() {
      const integrations = [slackIntegration, otherSlackIntegration, discordIntegration];
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/`,
        body: integrations,
        match: [MockApiClient.matchQuery({integrationType: 'messaging'})],
      });
      for (const integration of integrations) {
        MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/integrations/${integration.id}/channels/`,
          body: {
            results: [{id: 'C123', name: 'alerts', display: '#alerts', type: 'text'}],
          },
        });
      }
    }

    async function enableIntegrationAlerts() {
      await openAlertFrequency();
      await userEvent.click(
        await screen.findByRole('checkbox', {
          name: 'Integration (Slack, Discord, MS Teams, etc.)',
        })
      );
    }

    it('slugifies a typed project name and creates the project with it', async () => {
      const {createRequest} = mockProjectCreation('python-django', 'python-django');
      render(<ScmCreateProject />, {organization});
      await selectDjango();

      const projectName = screen.getByRole('textbox', {name: 'Project name'});
      expect(projectName).toHaveValue('python-django');
      await userEvent.clear(projectName);
      await userEvent.type(projectName, 'My API');
      expect(projectName).toHaveValue('my-api');

      await userEvent.click(screen.getByRole('button', {name: 'Create project'}));
      await waitFor(() =>
        expect(createRequest).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({data: expect.objectContaining({name: 'my-api'})})
        )
      );
    });

    it('requires a team when there is no admin team to default to', async () => {
      const readOnlyTeam = TeamFixture({id: '3', slug: 'read-only', access: []});
      TeamStore.reset();
      TeamStore.loadInitialData([readOnlyTeam]);
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/user-teams/`,
        body: [readOnlyTeam],
      });
      const {createRequest} = mockProjectCreation('python-django', 'python-django');
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/teams/`,
        body: [readOnlyTeam],
      });
      render(<ScmCreateProject />, {organization});
      await selectDjango();

      await userEvent.click(screen.getByRole('button', {name: 'Create project'}));

      expect(await screen.findByText('Please select a team')).toBeInTheDocument();
      expect(screen.getByRole('combobox', {name: 'Team'})).toHaveAttribute(
        'aria-invalid',
        'true'
      );
      expect(createRequest).not.toHaveBeenCalled();
    });

    it('hides the team selector for a member without an admin team', async () => {
      TeamStore.reset();
      TeamStore.loadInitialData([]);
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/user-teams/`,
        body: [],
      });
      const memberOrganization = OrganizationFixture({
        access: ['org:read', 'project:read', 'team:read'],
        allowMemberProjectCreation: true,
      });
      render(<ScmCreateProject />, {organization: memberOrganization});

      expect(
        await screen.findByRole('textbox', {name: 'Project name'})
      ).toBeInTheDocument();
      expect(screen.queryByRole('combobox', {name: 'Team'})).not.toBeInTheDocument();
    });

    it('starts the alert section collapsed', async () => {
      render(<ScmCreateProject />, {organization});

      const toggle = await screen.findByRole('button', {name: 'Alert frequency'});
      expect(
        screen.queryByRole('radiogroup', {name: 'Alert frequency'})
      ).not.toBeInTheDocument();

      await userEvent.click(toggle);
      expect(
        screen.getByRole('radiogroup', {name: 'Alert frequency'})
      ).toBeInTheDocument();
    });

    it('hides the notification options when alerts are set up later', async () => {
      render(<ScmCreateProject />, {organization});
      await openAlertFrequency();
      expect(screen.getByRole('group', {name: 'Notify via'})).toBeInTheDocument();

      await userEvent.click(
        screen.getByRole('radio', {name: "I'll set up alerts later"})
      );

      await waitFor(() =>
        expect(screen.queryByRole('group', {name: 'Notify via'})).not.toBeInTheDocument()
      );
    });

    it('tracks alert setting and threshold edits', async () => {
      const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
      render(<ScmCreateProject />, {organization});
      await openAlertFrequency();

      await userEvent.click(screen.getByRole('radio', {name: 'Custom threshold'}));
      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'Alert threshold'}),
        '5'
      );

      expect(screen.getByRole('spinbutton', {name: 'Alert threshold'})).toHaveValue(105);
      expect(trackAnalyticsSpy).toHaveBeenCalledWith(
        'project_creation.project_details_alert_selected',
        expect.objectContaining({option: 'custom', variant: 'scm'})
      );
      expect(trackAnalyticsSpy).toHaveBeenCalledWith(
        'project_creation.alert_threshold_edited',
        expect.objectContaining({field: 'threshold', variant: 'scm'})
      );
    });

    it('shows the messaging rule when the Integration checkbox is checked', async () => {
      mockMessagingIntegrations();
      const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
      render(<ScmCreateProject />, {organization});
      await openAlertFrequency();
      expect(screen.queryByLabelText('channel')).not.toBeInTheDocument();

      await userEvent.click(
        await screen.findByRole('checkbox', {
          name: 'Integration (Slack, Discord, MS Teams, etc.)',
        })
      );

      expect(await screen.findByLabelText('channel')).toBeInTheDocument();
      expect(screen.getByLabelText('provider')).toBeInTheDocument();
      expect(screen.getByLabelText('integration')).toBeInTheDocument();
      // The provider sentence's fragments are direct text nodes of one column,
      // so they read as one string around the three pickers.
      expect(
        screen.getByText('Send notification to the workspace to')
      ).toBeInTheDocument();
      expect(trackAnalyticsSpy).toHaveBeenCalledWith(
        'project_creation.notify_integration_toggled',
        expect.objectContaining({enabled: true, variant: 'scm'})
      );
    });

    it('disables the Integration checkbox when the plan lacks alert-rule integrations', async () => {
      jest
        .spyOn(integrationUtil, 'getIntegrationFeatureGate')
        .mockReturnValue({
          IntegrationFeatures: p =>
            p.children({
              disabled: true,
              disabledReason: 'Requires Team Plan or above',
              ungatedFeatures: [],
              gatedFeatureGroups: [],
            }),
          FeatureList: () => null,
        });
      mockMessagingIntegrations();
      render(<ScmCreateProject />, {organization});
      await openAlertFrequency();

      const checkbox = await screen.findByRole('checkbox', {
        name: 'Integration (Slack, Discord, MS Teams, etc.)',
      });
      expect(checkbox).toBeDisabled();
      await userEvent.hover(checkbox.parentElement!);
      expect(await screen.findByText('Requires Team Plan or above')).toBeInTheDocument();
    });

    it('attributes messaging installs to project creation', async () => {
      for (const providerKey of ['slack', 'discord', 'msteams']) {
        MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/config/integrations/`,
          body: {providers: [GitHubIntegrationProviderFixture({key: providerKey})]},
          match: [MockApiClient.matchQuery({provider_key: providerKey})],
        });
      }
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/pipeline/integration_pipeline/`,
        method: 'POST',
        body: {},
      });
      const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
      renderGlobalModal();
      render(<ScmCreateProject />, {organization});
      await openAlertFrequency();

      await userEvent.click(
        await screen.findByRole('button', {name: /connect to messaging/i})
      );
      const addButtons = await screen.findAllByRole('button', {name: /add integration/i});
      await userEvent.click(addButtons[0]!);

      expect(trackAnalyticsSpy).toHaveBeenCalledWith(
        'integrations.installation_start',
        expect.objectContaining({
          view: MessagingIntegrationAnalyticsView.PROJECT_CREATION,
          variant: 'scm',
        })
      );
    });

    it('shows the validation error for a typed channel that does not exist', async () => {
      mockMessagingIntegrations();
      const validateRequest = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/${slackIntegration.id}/channel-validate/`,
        body: {valid: false, detail: 'Channel not found'},
      });
      render(<ScmCreateProject />, {organization});
      await enableIntegrationAlerts();

      await userEvent.type(await screen.findByLabelText('channel'), '#missing{Enter}');

      expect(await screen.findByText('Channel not found')).toBeInTheDocument();
      expect(validateRequest).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({query: {channel: '#missing'}})
      );
      expect(screen.getByLabelText('channel')).toHaveAttribute('aria-invalid', 'true');
    });

    it('does not validate a channel picked from the list', async () => {
      mockMessagingIntegrations();
      const validateRequest = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/${slackIntegration.id}/channel-validate/`,
        body: {valid: true},
      });
      render(<ScmCreateProject />, {organization});
      await enableIntegrationAlerts();

      await selectEvent.select(await screen.findByLabelText('channel'), '#alerts');

      expect(validateRequest).not.toHaveBeenCalled();
    });

    it('clears the channel when the integration changes', async () => {
      mockMessagingIntegrations();
      render(<ScmCreateProject />, {organization});
      await enableIntegrationAlerts();
      await selectEvent.select(await screen.findByLabelText('channel'), '#alerts');
      expect(screen.getByText('#alerts')).toBeInTheDocument();

      await selectEvent.select(
        screen.getByLabelText('integration'),
        otherSlackIntegration.name
      );

      expect(screen.queryByText('#alerts')).not.toBeInTheDocument();
    });

    it('tracks provider, integration and channel changes', async () => {
      mockMessagingIntegrations();
      const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
      render(<ScmCreateProject />, {organization});
      await enableIntegrationAlerts();

      await selectEvent.select(await screen.findByLabelText('channel'), '#alerts');
      await selectEvent.select(
        screen.getByLabelText('integration'),
        otherSlackIntegration.name
      );
      await selectEvent.select(screen.getByLabelText('provider'), 'Discord');

      expect(trackAnalyticsSpy).toHaveBeenCalledWith(
        'project_creation.notify_channel_changed',
        expect.objectContaining({variant: 'scm'})
      );
      expect(trackAnalyticsSpy).toHaveBeenCalledWith(
        'project_creation.notify_integration_changed',
        expect.objectContaining({variant: 'scm'})
      );
      expect(trackAnalyticsSpy).toHaveBeenCalledWith(
        'project_creation.notify_provider_changed',
        expect.objectContaining({provider: 'discord', variant: 'scm'})
      );
    });
  });

  describe('agent setup', () => {
    const agentOrganization = OrganizationFixture({
      features: [...organization.features, 'onboarding-agentic-setup'],
    });
    const endpoint = '/organizations/org-slug/onboarding/agent/runs/';

    function mockAgentRun(
      run: AgenticProgressRun = AgenticProgressRunFixture(),
      progressStatusCode = 200
    ) {
      return MockApiClient.addMockResponse({
        url: endpoint,
        method: 'POST',
        body: (_url: string, options: RequestOptions) => {
          const initialized = {...run, ...options.data};
          MockApiClient.addMockResponse({
            url: endpoint + initialized.runId + '/',
            statusCode: progressStatusCode,
            body: progressStatusCode === 200 ? initialized : {detail: 'Unavailable'},
          });
          return initialized;
        },
      });
    }

    it('keeps browser setup when the agent feature is disabled', async () => {
      const request = mockAgentRun();
      render(<ScmCreateProject />, {organization});

      expect(
        await screen.findByRole('textbox', {name: 'Project name'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('heading', {name: 'Set up Sentry using your coding agent'})
      ).not.toBeInTheDocument();
      expect(request).not.toHaveBeenCalled();
    });

    it('initializes its own session without changing the onboarding session', async () => {
      const onboardingSession = {
        agenticProgressClientRunId: 'onboarding-run',
        agenticProgressOnboardingCode: 'onboarding-code',
        selectedPlatform: pythonPlatform,
      };
      sessionStorage.setItem('onboarding', JSON.stringify(onboardingSession));
      const request = mockAgentRun();
      render(<ScmCreateProject />, {organization: agentOrganization});

      expect(
        await screen.findByRole('heading', {
          name: 'Set up Sentry using your coding agent',
        })
      ).toBeInTheDocument();
      await waitFor(() => expect(request).toHaveBeenCalledTimes(1));
      const session = request.mock.calls[0]?.[1]?.data;
      expect(session.origin).toBe('project_creation');
      expect(session.clientRunId).not.toBe(onboardingSession.agenticProgressClientRunId);
      expect(session.onboardingCode).toBeUndefined();
      expect(
        screen.getByText('Detects your stack and adds the right SDK')
      ).toBeInTheDocument();
      expect(JSON.parse(sessionStorage.getItem('onboarding') ?? '{}')).toEqual(
        onboardingSession
      );
      expect(sessionStorage.getItem(WIZARD_KEY)).toBeNull();
    });

    it('uses the same page heading for agent and manual setup', async () => {
      const request = mockAgentRun();
      render(<ScmCreateProject />, {organization: agentOrganization});
      await waitFor(() => expect(request).toHaveBeenCalledTimes(1));

      expect(
        screen.getByRole('heading', {level: 1, name: 'Create a project'})
      ).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: /Set up manually/}));
      expect(
        await screen.findByRole('textbox', {name: 'Project name'})
      ).toBeInTheDocument();
      // The agent view stays mounted (hidden) after switching, so both h1s exist.
      const headings = screen.getAllByRole('heading', {level: 1});
      expect(headings.map(heading => heading.textContent)).toEqual([
        'Create a project',
        'Create a project',
      ]);
    });

    it('keeps the run and manual form choices when switching setup methods', async () => {
      const request = mockAgentRun();
      render(<ScmCreateProject />, {organization: agentOrganization});
      await waitFor(() => expect(request).toHaveBeenCalledTimes(1));

      await userEvent.click(screen.getByRole('button', {name: /Set up manually/}));
      const projectName = await screen.findByRole('textbox', {name: 'Project name'});
      await userEvent.type(projectName, 'custom-project-name');
      await userEvent.click(
        screen.getByRole('button', {name: 'Set up with your coding agent'})
      );

      expect(
        await screen.findByRole('heading', {
          name: 'Set up Sentry using your coding agent',
        })
      ).toBeInTheDocument();
      expect(request).toHaveBeenCalledTimes(1);
      await userEvent.click(screen.getByRole('button', {name: /Set up manually/}));
      expect(await screen.findByRole('textbox', {name: 'Project name'})).toHaveValue(
        'custom-project-name'
      );
      expect(request).toHaveBeenCalledTimes(1);
    });

    it('associates setup interactions with the server run ID', async () => {
      mockClipboard();
      const user = userEvent.setup();
      const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
      const clickTrackingSpy = jest.fn();
      const run = AgenticProgressRunFixture();
      const request = MockApiClient.addMockResponse({
        url: endpoint,
        method: 'POST',
        body: run,
      });
      const progressRequest = MockApiClient.addMockResponse({
        url: endpoint + run.runId + '/',
        body: run,
      });
      const handoffRequest = MockApiClient.addMockResponse({
        url: `/organizations/${agentOrganization.slug}/agent-handoff/prompts/`,
        method: 'POST',
        body: {
          code: 'sntryh_example',
          handoffId: 'b'.repeat(32),
          expiresAt: new Date(Date.now() + 300_000).toISOString(),
        },
      });
      render(
        <TrackingContextProvider value={clickTrackingSpy}>
          <ScmCreateProject />
        </TrackingContextProvider>,
        {organization: agentOrganization}
      );
      await waitFor(() => expect(progressRequest).toHaveBeenCalled());
      expect(request.mock.calls[0]?.[1]?.data).toEqual({
        clientRunId: expect.any(String),
        origin: 'project_creation',
      });

      await user.click(screen.getByRole('button', {name: 'Copy prompt'}));
      await waitFor(() =>
        expect(handoffRequest).toHaveBeenCalledWith(
          `/organizations/${agentOrganization.slug}/agent-handoff/prompts/`,
          expect.objectContaining({
            data: {context: {runId: run.runId}, flow: 'create_project'},
          })
        )
      );
      await waitFor(() =>
        expect(trackAnalyticsSpy).toHaveBeenCalledWith(
          'project_creation.agent_setup_command_copied',
          expect.objectContaining({
            source: 'prompt',
            variant: 'scm',
            handoff_id: 'b'.repeat(32),
            run_id: run.runId,
          })
        )
      );

      await user.click(screen.getByText('sntryh_****'));
      expect(trackAnalyticsSpy).toHaveBeenCalledWith(
        'project_creation.agent_setup_snippet_selected',
        expect.objectContaining({source: 'prompt', run_id: run.runId})
      );

      await user.click(screen.getByRole('button', {name: /Set up manually/}));
      expect(trackAnalyticsSpy).toHaveBeenCalledWith(
        'project_creation.agent_setup_manual_clicked',
        expect.objectContaining({
          organization: agentOrganization,
          variant: 'scm',
          run_id: run.runId,
        })
      );
      await user.click(
        screen.getByRole('button', {name: 'Set up with your coding agent'})
      );
      expect(clickTrackingSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          analyticsEventKey: 'project_creation.agent_setup_return_clicked',
          analyticsParams: expect.objectContaining({run_id: run.runId}),
        })
      );
    });

    it('restarts failed initialization with a fresh session', async () => {
      const failedRequest = MockApiClient.addMockResponse({
        url: endpoint,
        method: 'POST',
        statusCode: 503,
        body: {detail: 'Unavailable'},
      });
      render(<ScmCreateProject />, {organization: agentOrganization});
      expect(
        await screen.findByText(
          'Could not prepare agent setup. Try again or set up manually.'
        )
      ).toBeInTheDocument();
      const originalSession = failedRequest.mock.calls[0]?.[1]?.data;
      const retryRequest = mockAgentRun();

      await userEvent.click(screen.getByRole('button', {name: 'Try again'}));
      await waitFor(() => expect(retryRequest).toHaveBeenCalledTimes(1));
      const replacementSession = retryRequest.mock.calls[0]?.[1]?.data;
      expect(replacementSession.clientRunId).not.toBe(originalSession.clientRunId);
      expect(replacementSession.onboardingCode).toBeUndefined();
      await waitFor(() =>
        expect(
          screen.queryByText(
            'Could not prepare agent setup. Try again or set up manually.'
          )
        ).not.toBeInTheDocument()
      );
    });

    it('offers retry and browser setup after the agent run fails', async () => {
      mockAgentRun(
        AgenticProgressRunFixture({
          runStatus: 'failed',
          stages: [
            {stage: 'connect_agent', status: 'completed', eventNote: null, extra: null},
          ],
        })
      );
      render(<ScmCreateProject />, {organization: agentOrganization});

      expect(
        await screen.findByRole('heading', {name: 'Setup Didn’t Finish'})
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Try again'})).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: /Set up manually/}));
      expect(
        await screen.findByRole('textbox', {name: 'Project name'})
      ).toBeInTheDocument();
    });

    it('refreshes failed progress without creating another run', async () => {
      const request = mockAgentRun(AgenticProgressRunFixture(), 503);
      render(<ScmCreateProject />, {organization: agentOrganization});
      expect(
        await screen.findByText(
          'Could not refresh setup progress. Your agent can continue working. Try refreshing progress.'
        )
      ).toBeInTheDocument();
      const session = request.mock.calls[0]?.[1]?.data;
      const progressRequest = MockApiClient.addMockResponse({
        url: endpoint + AgenticProgressRunFixture().runId + '/',
        body: AgenticProgressRunFixture({
          ...session,
          stages: [
            {stage: 'connect_agent', status: 'completed', eventNote: null, extra: null},
          ],
        }),
      });

      await userEvent.click(screen.getByRole('button', {name: 'Refresh progress'}));
      expect(
        await screen.findByRole('heading', {name: 'Your Agent Is Setting Up Sentry'})
      ).toBeInTheDocument();
      expect(progressRequest).toHaveBeenCalledTimes(1);
      expect(request).toHaveBeenCalledTimes(1);
    });

    it('shows created projects and a test issue when setup completes', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/projects/',
        body: [
          ProjectFixture({slug: 'frontend'}),
          ProjectFixture({id: '2', slug: 'backend'}),
        ],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/issues/123/',
        body: GroupFixture({id: '123'}),
      });
      mockAgentRun(
        AgenticProgressRunFixture({
          runStatus: 'completed',
          continueUpdates: false,
          stages: [
            {stage: 'connect_agent', status: 'completed', eventNote: null, extra: null},
            {
              stage: 'create_project',
              status: 'completed',
              eventNote: null,
              extra: {projectSlugs: ['frontend', 'backend']},
            },
            {
              stage: 'receive_verification_error',
              status: 'completed',
              eventNote: null,
              extra: {issueIds: ['123']},
            },
          ],
        })
      );
      render(<ScmCreateProject />, {organization: agentOrganization});

      expect(
        await screen.findByRole('heading', {name: 'Your Projects Are Ready'})
      ).toBeInTheDocument();
      expect(screen.getByText('Created 2 projects')).toBeInTheDocument();
      expect(
        await screen.findByRole('link', {name: /Check out your first issue/})
      ).toHaveAttribute(
        'href',
        '/organizations/org-slug/issues/123/?referrer=project-creation-agentic-first-issue'
      );
      expect(screen.getByRole('button', {name: 'View projects'})).toHaveAttribute(
        'href',
        '/organizations/org-slug/insights/projects/'
      );
    });

    it('returns to the saved browser setup from getting-started', async () => {
      persistWizardSession();
      const request = mockAgentRun();
      render(<ScmCreateProject />, {
        organization: agentOrganization,
        initialRouterConfig: returningRouterConfig,
      });

      expect(
        await screen.findByRole('textbox', {name: 'Project name'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('heading', {name: 'Set up Sentry using your coding agent'})
      ).not.toBeInTheDocument();
      expect(request).not.toHaveBeenCalled();
    });

    it.each(['inactive', 'active'] as const)(
      'restores browser setup on browser-back for an %s project',
      async projectState => {
        const isProjectActive = projectState === 'active';
        const project = ProjectFixture({
          id: CREATED_PROJECT_ID,
          slug: 'python',
          platform: 'python',
          firstEvent: isProjectActive ? new Date().toISOString() : null,
        });
        ProjectsStore.loadInitialData([project]);
        const overviewRequest = MockApiClient.addMockResponse({
          url: '/projects/org-slug/python/overview/',
          body: project,
        });
        const deletion = Promise.withResolvers<void>();
        const deleteRequest = MockApiClient.addMockResponse({
          url: '/projects/org-slug/python/',
          method: 'DELETE',
          body: {},
          asyncDelay: deletion.promise,
        });
        const runRequest = mockAgentRun();
        const {router} = render(<Outlet />, {
          organization: agentOrganization,
          initialRouterConfig: {
            routes: [
              '/organizations/:orgId/projects/',
              '/organizations/:orgId/insights/projects/',
            ],
            location: {pathname: '/organizations/org-slug/projects/new/'},
            children: [
              {path: 'new/', element: <ScmCreateProject />},
              {
                path: ':projectId/getting-started/',
                element: (
                  <PlatformDocHeader
                    platform={{...pythonPlatform, id: 'python'}}
                    projectSlug={project.slug}
                    projectCreationVariant="scm"
                  />
                ),
              },
            ],
          },
        });
        await waitFor(() => expect(runRequest).toHaveBeenCalledTimes(1));
        await userEvent.click(screen.getByRole('button', {name: /Set up manually/}));
        await screen.findByRole('textbox', {name: 'Project name'});
        persistWizardSession({
          projectDetailsForm: {projectName: 'restored-name', teamSlug: adminTeam.slug},
        });
        router.navigate('/organizations/org-slug/projects/python/getting-started/', {
          state: FROM_PROJECT_CREATION_STATE,
        });
        await waitFor(() => expect(overviewRequest).toHaveBeenCalled());

        router.navigate(-1);

        if (!isProjectActive) {
          await waitFor(() => expect(deleteRequest).toHaveBeenCalledTimes(1));
          expect(
            screen.getByRole('heading', {name: 'Configure Python SDK'})
          ).toBeInTheDocument();
          expect(router.location.pathname).toBe(
            '/organizations/org-slug/projects/python/getting-started/'
          );
          expect(runRequest).toHaveBeenCalledTimes(1);

          await act(() => {
            deletion.resolve();
            return deletion.promise;
          });
        }

        expect(await screen.findByDisplayValue('restored-name')).toBeInTheDocument();
        expect(router.location.query).toEqual({
          referrer: 'getting-started',
          project: CREATED_PROJECT_ID,
        });
        expect(runRequest).toHaveBeenCalledTimes(1);
        expect(deleteRequest).toHaveBeenCalledTimes(isProjectActive ? 0 : 1);
      }
    );

    it('does not initialize a run for a user who cannot create projects', async () => {
      const teamsRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/user-teams/',
        body: [],
      });
      const request = mockAgentRun();
      render(<ScmCreateProject />, {
        organization: OrganizationFixture({
          features: ['onboarding-agentic-setup'],
          access: ['org:read', 'project:read'],
          allowMemberProjectCreation: false,
        }),
      });

      await waitFor(() => expect(teamsRequest).toHaveBeenCalled());
      expect(request).not.toHaveBeenCalled();
      expect(
        screen.queryByRole('button', {name: /Set up manually/})
      ).not.toBeInTheDocument();
    });
  });
});
