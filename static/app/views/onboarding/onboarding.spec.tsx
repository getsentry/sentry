import {AgenticProgressRunFixture} from 'sentry-fixture/agenticProgressRun';
import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';
import {ProjectFixture} from 'sentry-fixture/project';
import {ProjectKeysFixture} from 'sentry-fixture/projectKeys';
import {RepositoryFixture} from 'sentry-fixture/repository';
import {TeamFixture} from 'sentry-fixture/team';

import {
  act,
  fireEvent,
  render,
  renderGlobalModal,
  renderHookWithProviders,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {useAnalyticsArea} from 'sentry/components/analyticsArea';
import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {
  OnboardingContextProvider,
  useOnboardingContext,
} from 'sentry/components/onboarding/onboardingContext';
import * as useRecentCreatedProjectHook from 'sentry/components/onboarding/useRecentCreatedProject';
import {OnboardingDrawerStore} from 'sentry/stores/onboardingDrawerStore';
import {OrganizationStore} from 'sentry/stores/organizationStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {TeamStore} from 'sentry/stores/teamStore';
import type {Organization} from 'sentry/types/organization';
import type {PlatformKey} from 'sentry/types/platform';
import {trackAnalytics} from 'sentry/utils/analytics';

import * as checklistWorkflowModule from './checklistWorkflow/onboardingChecklistWorkflow';
import * as onboardingSkipButtonModule from './components/onboardingSkipButton';
import OnboardingLayout from './layout';
import Onboarding, {OnboardingWithoutContext} from './onboarding';

jest.mock('sentry/utils/analytics');

function AreaProbe() {
  return <div data-test-id="analytics-area">{useAnalyticsArea()}</div>;
}

describe('Onboarding', () => {
  beforeAll(() => {
    TeamStore.loadInitialData([TeamFixture()], false);
  });
  beforeEach(() => {
    ProjectsStore.reset();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/config/integrations/',
      body: {providers: [GitHubIntegrationProviderFixture()]},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/',
      body: [],
    });
    MockApiClient.addMockResponse({url: '/organizations/org-slug/repos/', body: []});
  });
  afterEach(() => {
    MockApiClient.clearMockResponses();
    sessionStorage.clear();
    jest.clearAllMocks();
  });

  it('renders SCM welcome without a feature or experiment assignment', () => {
    render(
      <OnboardingContextProvider>
        <OnboardingWithoutContext />
      </OnboardingContextProvider>,
      {
        organization: OrganizationFixture({features: [], experiments: {}}),
        initialRouterConfig: {
          location: {pathname: '/onboarding/org-slug/welcome/'},
          route: '/onboarding/:orgId/:step/',
        },
      }
    );

    expect(screen.getByRole('heading', {name: /Code breaks/})).toBeInTheDocument();
    expect(screen.getByText('Error monitoring')).toBeInTheDocument();
    expect(screen.getByText('Tracing')).toBeInTheDocument();
    expect(screen.getByText('Session replay')).toBeInTheDocument();
    expect(screen.getByTestId('onboarding-welcome-start')).toBeInTheDocument();
  });

  describe('welcome screen analytics', () => {
    it('calls trackAnalytics on mount', () => {
      render(
        <OnboardingContextProvider>
          <OnboardingWithoutContext />
        </OnboardingContextProvider>,
        {
          initialRouterConfig: {
            location: {pathname: '/onboarding/org-slug/welcome/'},
            route: '/onboarding/:orgId/:step/',
          },
        }
      );

      expect(trackAnalytics).toHaveBeenCalledWith(
        'onboarding.scm_welcome_step_viewed',
        expect.objectContaining({
          organization: expect.objectContaining({slug: 'org-slug'}),
        })
      );
    });

    it('fires the welcome event once when a stale platform is cleaned up', async () => {
      // The cleanup below writes onboarding state, which changes the context
      // value identity and re-runs the effect. The analytics event must not
      // ride along with that second pass.
      sessionStorage.setItem(
        'onboarding',
        JSON.stringify({
          selectedPlatform: {
            key: 'javascript-nextjs',
            type: 'framework',
            language: 'javascript',
            category: 'browser',
          },
        })
      );

      render(
        <OnboardingContextProvider>
          <OnboardingWithoutContext />
        </OnboardingContextProvider>,
        {
          initialRouterConfig: {
            location: {pathname: '/onboarding/org-slug/welcome/'},
            route: '/onboarding/:orgId/:step/',
          },
        }
      );

      await waitFor(() => {
        expect(
          JSON.parse(sessionStorage.getItem('onboarding') ?? '{}')
        ).not.toHaveProperty('selectedPlatform');
      });

      expect(
        jest
          .mocked(trackAnalytics)
          .mock.calls.filter(call => call[0] === 'onboarding.scm_welcome_step_viewed')
      ).toHaveLength(1);
    });

    it('calls trackAnalytics and onComplete on next button click', async () => {
      const {router} = render(
        <OnboardingContextProvider>
          <OnboardingWithoutContext />
        </OnboardingContextProvider>,
        {
          initialRouterConfig: {
            location: {pathname: '/onboarding/org-slug/welcome/'},
            route: '/onboarding/:orgId/:step/',
          },
        }
      );

      await userEvent.click(screen.getByTestId('onboarding-welcome-start'));

      expect(trackAnalytics).toHaveBeenCalledWith(
        'onboarding.scm_welcome_continue_clicked',
        expect.objectContaining({
          organization: expect.objectContaining({slug: 'org-slug'}),
        })
      );

      await waitFor(() => {
        expect(router.location.pathname).toBe('/onboarding/org-slug/scm-connect/');
      });
    });

    it('calls trackAnalytics and activateSidebar on skip click', async () => {
      jest.useFakeTimers();
      const openSpy = jest.spyOn(OnboardingDrawerStore, 'open');

      try {
        render(
          <OnboardingContextProvider>
            <OnboardingWithoutContext />
          </OnboardingContextProvider>,
          {
            initialRouterConfig: {
              location: {pathname: '/onboarding/org-slug/welcome/'},
              route: '/onboarding/:orgId/:step/',
            },
          }
        );

        renderGlobalModal();
        await userEvent.click(screen.getByRole('button', {name: 'Skip setup'}), {
          delay: null,
        });
        const dialog = within(screen.getByRole('dialog'));
        await userEvent.click(
          dialog.getByRole('button', {name: "I'll read the docs myself"}),
          {delay: null}
        );

        expect(trackAnalytics).toHaveBeenCalledWith(
          'onboarding.scm_header_skip_clicked',
          expect.objectContaining({
            organization: expect.objectContaining({slug: 'org-slug'}),
          })
        );

        jest.runAllTimers();

        expect(openSpy).toHaveBeenCalled();
      } finally {
        jest.useRealTimers();
        openSpy.mockRestore();
      }
    });
  });

  describe('onboarding-with-checklist-workflow experiment', () => {
    const checklistOrganization = OrganizationFixture({
      features: ['onboarding-with-checklist-workflow'],
    });

    afterEach(() => {
      jest.restoreAllMocks();
    });

    it('renders the current flow for control', () => {
      render(<Onboarding />, {
        organization: OrganizationFixture({features: []}),
        initialRouterConfig: {
          location: {pathname: '/onboarding/org-slug/welcome/'},
          route: '/onboarding/:orgId/:step/',
        },
      });

      expect(screen.getByRole('heading', {name: /Code breaks/})).toBeInTheDocument();
      expect(
        screen.queryByRole('heading', {name: 'Onboarding checklist'})
      ).not.toBeInTheDocument();
    });

    it('renders the checklist workflow for treatment', () => {
      render(<Onboarding />, {
        organization: checklistOrganization,
        initialRouterConfig: {
          location: {pathname: '/onboarding/org-slug/welcome/'},
          route: '/onboarding/:orgId/:step/',
        },
      });

      expect(
        screen.getByRole('heading', {name: 'Onboarding checklist'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('heading', {name: /Code breaks/})
      ).not.toBeInTheDocument();
    });

    it('nests control in the classic analytics area', () => {
      jest
        .spyOn(onboardingSkipButtonModule, 'OnboardingSkipButton')
        .mockImplementation(AreaProbe);

      render(<OnboardingLayout />, {
        organization: OrganizationFixture({features: []}),
        initialRouterConfig: {
          location: {pathname: '/onboarding/org-slug/welcome/'},
          route: '/onboarding/:orgId/:step/',
          children: [{index: true, element: <Onboarding />}],
        },
      });

      expect(screen.getByTestId('analytics-area')).toHaveTextContent(
        'onboarding.welcome.classic'
      );
    });

    it('nests treatment in the checklist analytics area', () => {
      jest
        .spyOn(checklistWorkflowModule, 'OnboardingChecklistWorkflow')
        .mockImplementation(AreaProbe);

      render(<OnboardingLayout />, {
        organization: checklistOrganization,
        initialRouterConfig: {
          location: {pathname: '/onboarding/org-slug/welcome/'},
          route: '/onboarding/:orgId/:step/',
          children: [{index: true, element: <Onboarding />}],
        },
      });

      expect(screen.getByTestId('analytics-area')).toHaveTextContent(
        'onboarding.welcome.checklist'
      );
    });
  });

  it('redirects the retired select-platform route to welcome', async () => {
    const {router} = render(
      <OnboardingContextProvider>
        <OnboardingWithoutContext />
      </OnboardingContextProvider>,
      {
        initialRouterConfig: {
          location: {pathname: '/onboarding/org-slug/select-platform/'},
          route: '/onboarding/:orgId/:step/',
        },
      }
    );

    await waitFor(() => {
      expect(router.location.pathname).toBe('/onboarding/org-slug/welcome/');
    });
  });

  describe('project creation permission', () => {
    const memberAccess: Organization['access'] = [
      'org:read',
      'project:read',
      'team:read',
    ];

    afterAll(() => {
      OrganizationStore.reset();
      TeamStore.reset();
      TeamStore.loadInitialData([TeamFixture()], false);
    });

    it('sends a member who cannot create projects to the projects list', async () => {
      TeamStore.loadUserTeams([TeamFixture()]);

      const {router} = render(
        <OnboardingContextProvider>
          <OnboardingWithoutContext />
        </OnboardingContextProvider>,
        {
          organization: OrganizationFixture({
            access: memberAccess,
            allowMemberProjectCreation: false,
          }),
          initialRouterConfig: {
            location: {pathname: '/onboarding/org-slug/scm-platform-features/'},
            route: '/onboarding/:orgId/:step/',
          },
        }
      );

      await waitFor(() => {
        expect(router.location.pathname).toBe('/organizations/org-slug/projects/');
      });
    });

    it('lets a member continue when the org allows member project creation', async () => {
      TeamStore.loadUserTeams([TeamFixture()]);

      render(
        <OnboardingContextProvider>
          <OnboardingWithoutContext />
        </OnboardingContextProvider>,
        {
          organization: OrganizationFixture({
            access: memberAccess,
            allowMemberProjectCreation: true,
          }),
          initialRouterConfig: {
            location: {pathname: '/onboarding/org-slug/welcome/'},
            route: '/onboarding/:orgId/:step/',
          },
        }
      );

      expect(await screen.findByTestId('onboarding-welcome-start')).toBeInTheDocument();
    });

    it('lets a Team Admin member continue when member project creation is off', async () => {
      TeamStore.loadUserTeams([
        TeamFixture({teamRole: 'admin', access: ['team:read', 'team:admin']}),
      ]);

      render(
        <OnboardingContextProvider>
          <OnboardingWithoutContext />
        </OnboardingContextProvider>,
        {
          organization: OrganizationFixture({
            access: memberAccess,
            allowMemberProjectCreation: false,
          }),
          initialRouterConfig: {
            location: {pathname: '/onboarding/org-slug/welcome/'},
            route: '/onboarding/:orgId/:step/',
          },
        }
      );

      expect(await screen.findByTestId('onboarding-welcome-start')).toBeInTheDocument();
    });

    it('waits for fetched teams before redirecting a Team Admin member', async () => {
      // More than one page of org teams leaves the user's teams to a separate fetch.
      TeamStore.reset();
      TeamStore.loadInitialData([], true, null);
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/user-teams/',
        body: [TeamFixture({teamRole: 'admin', access: ['team:read', 'team:admin']})],
      });
      const organization = OrganizationFixture({
        access: memberAccess,
        allowMemberProjectCreation: false,
      });
      // useUserTeams reads the org from the store, which the org route fills in the app.
      OrganizationStore.onUpdate(organization, {replace: true});

      const {router} = render(
        <OnboardingContextProvider>
          <OnboardingWithoutContext />
        </OnboardingContextProvider>,
        {
          organization,
          initialRouterConfig: {
            location: {pathname: '/onboarding/org-slug/welcome/'},
            route: '/onboarding/:orgId/:step/',
          },
        }
      );

      expect(await screen.findByTestId('onboarding-welcome-start')).toBeInTheDocument();
      expect(router.location.pathname).toBe('/onboarding/org-slug/welcome/');
    });
  });

  it('renders the setup docs step', async () => {
    const organization = OrganizationFixture();
    const nextJsProject = ProjectFixture({
      platform: 'javascript-nextjs',
      id: '2',
      slug: 'javascript-nextjs-slug',
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sdks/`,
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sdk-defaults/`,
      body: {replaysSessionSampleRate: 0.1, replaysOnErrorSampleRate: 1},
    });

    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${nextJsProject.slug}/docs/javascript-nextjs-with-error-monitoring/`,
      body: null,
    });

    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${nextJsProject.slug}/`,
      body: [nextJsProject],
    });

    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${nextJsProject.slug}/issues/`,
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${nextJsProject.slug}/keys/`,
      method: 'GET',
      body: [ProjectKeysFixture()[0]],
    });

    jest
      .spyOn(useRecentCreatedProjectHook, 'useRecentCreatedProject')
      .mockImplementation(() => {
        return {
          project: nextJsProject,
          isProjectActive: false,
          isProjectUnavailable: false,
        };
      });

    render(
      <OnboardingContextProvider
        initialValue={{
          selectedPlatform: {
            key: nextJsProject.slug as PlatformKey,
            type: 'framework',
            language: 'javascript',
            category: 'browser',
            name: 'Next.js',
            link: 'https://docs.sentry.io/platforms/javascript/guides/nextjs/',
          },
          createdProject: {slug: nextJsProject.slug},
        }}
      >
        <OnboardingWithoutContext />
      </OnboardingContextProvider>,
      {
        initialRouterConfig: {
          location: {pathname: `/onboarding/${organization.slug}/setup-docs/`},
          route: '/onboarding/:orgId/:step/',
        },
      }
    );

    expect(await screen.findByText('Configure Next.js SDK')).toBeInTheDocument();
    // Loading this step directly has no previous step to exit, so the footer
    // offset must not wait on an exit animation.
    expect(
      screen.getAllByTestId('onboarding-step-setup-docs')[0]!.parentElement
    ).toHaveStyle({paddingBottom: '72px', marginBottom: '72px'});
  });

  it('stops waiting for the first error when the project cannot be loaded', async () => {
    // Earlier tests spy on the hook, and clearAllMocks keeps their stubs. This
    // test needs the real hook to see the failed overview request.
    jest.restoreAllMocks();
    const organization = OrganizationFixture();
    const nextJsProject = ProjectFixture({
      platform: 'javascript-nextjs',
      id: '2',
      slug: 'javascript-nextjs-slug',
      firstEvent: null,
    });
    ProjectsStore.loadInitialData([nextJsProject]);

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sdks/`,
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sdk-defaults/`,
      body: {replaysSessionSampleRate: 0.1, replaysOnErrorSampleRate: 1},
    });
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${nextJsProject.slug}/docs/javascript-nextjs-with-error-monitoring/`,
      body: null,
    });
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${nextJsProject.slug}/keys/`,
      body: [ProjectKeysFixture()[0]],
    });
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${nextJsProject.slug}/overview/`,
      statusCode: 404,
    });

    render(
      <OnboardingContextProvider
        initialValue={{
          selectedPlatform: {
            key: nextJsProject.slug as PlatformKey,
            type: 'framework',
            language: 'javascript',
            category: 'browser',
            name: 'Next.js',
            link: 'https://docs.sentry.io/platforms/javascript/guides/nextjs/',
          },
          createdProject: {slug: nextJsProject.slug},
        }}
      >
        <OnboardingWithoutContext />
      </OnboardingContextProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {pathname: `/onboarding/${organization.slug}/setup-docs/`},
          route: '/onboarding/:orgId/:step/',
        },
      }
    );

    expect(await screen.findByText("Can't check for errors")).toBeInTheDocument();
    expect(screen.queryByText('Waiting for error')).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Reload'})).toBeInTheDocument();
  });

  it('keeps a legacy session on the setup docs step after a refresh', async () => {
    // Sessions written before createdProject existed hold only the slug under
    // createdProjectSlug. A refresh on setup-docs must resolve it on the first
    // render rather than redirect before the context lifts it.
    const organization = OrganizationFixture();
    const nextJsProject = ProjectFixture({
      platform: 'javascript-nextjs',
      id: '2',
      slug: 'javascript-nextjs-slug',
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sdks/`,
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sdk-defaults/`,
      body: {replaysSessionSampleRate: 0.1, replaysOnErrorSampleRate: 1},
    });
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${nextJsProject.slug}/docs/javascript-nextjs-with-error-monitoring/`,
      body: null,
    });
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${nextJsProject.slug}/`,
      body: [nextJsProject],
    });
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${nextJsProject.slug}/issues/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${nextJsProject.slug}/keys/`,
      method: 'GET',
      body: [ProjectKeysFixture()[0]],
    });

    const recentCreatedProjectSpy = jest
      .spyOn(useRecentCreatedProjectHook, 'useRecentCreatedProject')
      .mockImplementation(() => ({
        project: nextJsProject,
        isProjectActive: false,
        isProjectUnavailable: false,
      }));

    sessionStorage.setItem(
      'onboarding',
      JSON.stringify({
        selectedPlatform: {
          key: 'javascript-nextjs',
          type: 'framework',
          language: 'javascript',
          category: 'browser',
          name: 'Next.js',
          link: 'https://docs.sentry.io/platforms/javascript/guides/nextjs/',
        },
        createdProjectSlug: nextJsProject.slug,
      })
    );

    const {router} = render(
      <OnboardingContextProvider>
        <OnboardingWithoutContext />
      </OnboardingContextProvider>,
      {
        initialRouterConfig: {
          location: {pathname: `/onboarding/${organization.slug}/setup-docs/`},
          route: '/onboarding/:orgId/:step/',
        },
      }
    );

    expect(await screen.findByText('Configure Next.js SDK')).toBeInTheDocument();
    expect(router.location.pathname).toBe(`/onboarding/${organization.slug}/setup-docs/`);
    expect(recentCreatedProjectSpy).toHaveBeenCalledWith(
      expect.objectContaining({projectSlug: nextJsProject.slug})
    );
  });

  it('does not render SDK data removal modal when going back', async () => {
    const organization = OrganizationFixture();
    const reactProject = ProjectFixture({
      platform: 'javascript-react',
      id: '2',
      slug: 'javascript-react-slug',
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sdks/`,
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sdk-defaults/`,
      body: {replaysSessionSampleRate: 0.1, replaysOnErrorSampleRate: 1},
    });

    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${reactProject.slug}/`,
      body: [reactProject],
    });

    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${reactProject.slug}/keys/`,
      method: 'GET',
      body: [ProjectKeysFixture()[0]],
    });

    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${reactProject.slug}/issues/`,
      body: [],
    });

    jest
      .spyOn(useRecentCreatedProjectHook, 'useRecentCreatedProject')
      .mockImplementation(() => {
        return {
          project: reactProject,
          isProjectActive: true,
          isProjectUnavailable: false,
        };
      });

    render(
      <OnboardingContextProvider
        initialValue={{
          selectedPlatform: {
            key: reactProject.slug as PlatformKey,
            type: 'framework',
            language: 'javascript',
            category: 'browser',
            name: 'React',
            link: 'https://docs.sentry.io/platforms/javascript/guides/react/',
          },
          createdProject: {slug: reactProject.slug},
        }}
      >
        <OnboardingWithoutContext />
      </OnboardingContextProvider>,
      {
        initialRouterConfig: {
          location: {pathname: `/onboarding/${organization.slug}/setup-docs/`},
          route: '/onboarding/:orgId/:step/',
        },
      }
    );

    // Await for the docs to be loaded
    await screen.findByText('Configure React SDK');

    renderGlobalModal();

    // Click on back button
    await userEvent.click(screen.getByRole('button', {name: 'Back'}));

    // Await for the modal to be open
    expect(
      screen.queryByText(/Are you sure you want to head back?/)
    ).not.toBeInTheDocument();
  });

  describe('SCM onboarding flow', () => {
    const scmOrganization = OrganizationFixture({features: ['onboarding-agentic-setup']});

    const githubProvider = GitHubIntegrationProviderFixture({features: ['commits']});

    const nextJsPlatform = {
      key: 'javascript-nextjs' as PlatformKey,
      type: 'framework' as const,
      language: 'javascript' as const,
      category: 'browser' as const,
      name: 'Next.js',
      link: 'https://docs.sentry.io/platforms/javascript/guides/nextjs/',
    };

    let agenticRunRequestMock: ReturnType<typeof MockApiClient.addMockResponse>;
    let resolveAgenticRunRequest: () => void;

    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: `/organizations/${scmOrganization.slug}/config/integrations/`,
        body: {providers: [githubProvider]},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${scmOrganization.slug}/integrations/`,
        body: [],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${scmOrganization.slug}/repos/`,
        body: [],
      });
      const agenticRun = AgenticProgressRunFixture();
      const agenticRunRequest = Promise.withResolvers<void>();
      resolveAgenticRunRequest = agenticRunRequest.resolve;
      agenticRunRequestMock = MockApiClient.addMockResponse({
        url: `/organizations/${scmOrganization.slug}/onboarding/agent/runs/`,
        method: 'POST',
        body: agenticRun,
        asyncDelay: agenticRunRequest.promise,
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${scmOrganization.slug}/onboarding/agent/runs/${agenticRun.runId}/`,
        body: AgenticProgressRunFixture({
          stages: [
            {stage: 'connect_agent', status: 'completed', eventNote: null, extra: null},
          ],
        }),
      });
    });

    type RenderOptions = {
      initialContext?: Parameters<typeof OnboardingContextProvider>[0]['initialValue'];
    };

    function renderFlow(
      organization: Organization,
      step: string,
      options?: RenderOptions
    ) {
      return render(
        <OnboardingContextProvider initialValue={options?.initialContext}>
          <OnboardingWithoutContext />
        </OnboardingContextProvider>,
        {
          organization,
          initialRouterConfig: {
            location: {pathname: `/onboarding/${organization.slug}/${step}/`},
            route: '/onboarding/:orgId/:step/',
          },
        }
      );
    }

    function renderOnboarding(step: string, options?: RenderOptions) {
      return renderFlow(scmOrganization, step, options);
    }

    it('redirects the retired scm-messaging route to welcome', async () => {
      const {router} = renderOnboarding('scm-messaging');

      await waitFor(() => {
        expect(router.location.pathname).toBe(
          `/onboarding/${scmOrganization.slug}/welcome/`
        );
      });
    });

    it('does not load a project named after the staged platform on setup-docs', async () => {
      // An unrelated project whose slug matches the platform key. Setup docs
      // must not adopt it, since Back from that step can delete the project.
      const unrelatedProject = ProjectFixture({
        id: '99',
        slug: nextJsPlatform.key,
        platform: nextJsPlatform.key,
      });
      ProjectsStore.loadInitialData([unrelatedProject]);
      const overviewMock = MockApiClient.addMockResponse({
        url: `/projects/${scmOrganization.slug}/${unrelatedProject.slug}/overview/`,
        body: unrelatedProject,
      });

      const {router} = renderOnboarding('setup-docs', {
        initialContext: {selectedPlatform: nextJsPlatform},
      });

      await waitFor(() => {
        expect(router.location.pathname).toBe(
          `/onboarding/${scmOrganization.slug}/scm-platform-features/`
        );
      });
      expect(overviewMock).not.toHaveBeenCalled();
      expect(screen.queryByText('Configure Next.js SDK')).not.toBeInTheDocument();
    });

    it('stages a ?platform= deep link on the platform step instead of setup-docs', async () => {
      const {router} = render(
        <OnboardingContextProvider>
          <OnboardingWithoutContext />
        </OnboardingContextProvider>,
        {
          organization: scmOrganization,
          initialRouterConfig: {
            location: {
              pathname: `/onboarding/${scmOrganization.slug}/setup-docs/`,
              query: {platform: nextJsPlatform.key},
            },
            route: '/onboarding/:orgId/:step/',
          },
        }
      );

      await waitFor(() => {
        expect(router.location.pathname).toBe(
          `/onboarding/${scmOrganization.slug}/scm-platform-features/`
        );
      });
      await waitFor(() => {
        expect(
          JSON.parse(sessionStorage.getItem('onboarding') ?? '{}').selectedPlatform?.key
        ).toBe(nextJsPlatform.key);
      });
    });

    it('navigates from welcome to scm-connect', async () => {
      const {router} = renderOnboarding('welcome');

      await userEvent.click(await screen.findByRole('button', {name: /Set up manually/}));

      // Wait for scm-connect to render and its queries to resolve so the
      // mounted-effect fetches hit the mocked endpoints before afterEach
      // clears responses.
      expect(await screen.findByText('GitHub')).toBeInTheDocument();

      expect(router.location.pathname).toBe(
        `/onboarding/${scmOrganization.slug}/scm-connect/`
      );
    });

    it('opens on the agent setup rather than the product interstitial', async () => {
      const {router} = renderOnboarding('welcome');

      expect(await screen.findByText('sntryh_****')).toBeInTheDocument();
      expect(agenticRunRequestMock.mock.calls[0]?.[1]?.data.origin).toBe('onboarding');
      expect(
        screen.getByRole('heading', {name: 'Set up Sentry using your coding agent'})
      ).toBeInTheDocument();
      expect(
        screen.getByText('Detects your stack and adds the right SDK')
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: /Set up manually/})).toBeInTheDocument();
      expect(screen.queryByTestId('onboarding-welcome-start')).not.toBeInTheDocument();
      expect(screen.queryByText('Error monitoring')).not.toBeInTheDocument();
      expect(router.location.pathname).toBe(
        `/onboarding/${scmOrganization.slug}/welcome/`
      );
    });

    it('selects the agent prompt on click and tracks its source', async () => {
      renderOnboarding('welcome');

      const prompt = await screen.findByText('sntryh_****');
      await userEvent.click(prompt);

      expect(window.getSelection()?.toString()).toContain('sntryh_****');
      expect(trackAnalytics).toHaveBeenCalledWith(
        'onboarding.scm_welcome_agent_snippet_selected',
        expect.objectContaining({organization: scmOrganization, source: 'prompt'})
      );
    });

    it('initializes the agentic run exactly once on welcome mount', async () => {
      renderOnboarding('welcome');

      await waitFor(() => expect(agenticRunRequestMock).toHaveBeenCalledTimes(1));
    });

    it('replaces setup instructions with agent progress', async () => {
      renderOnboarding('welcome');

      expect(await screen.findByText('sntryh_****')).toBeInTheDocument();

      act(resolveAgenticRunRequest);

      expect(await screen.findByText('Agent Connected')).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: /Set up manually/})
      ).not.toBeInTheDocument();
      expect(screen.queryByText('or')).not.toBeInTheDocument();
      expect(screen.queryByText('sntryh_****')).not.toBeInTheDocument();
    });

    it('opens Issues while agent setup is still in progress', async () => {
      const {router} = renderOnboarding('welcome');

      act(resolveAgenticRunRequest);

      await userEvent.click(await screen.findByRole('button', {name: "I'm finished"}));

      expect(router.location.pathname).toBe(
        `/organizations/${scmOrganization.slug}/issues/`
      );
    });

    it.each([
      {
        runStatus: 'failed',
        connectionStatus: 'failed',
        heading: 'Setup Didn’t Finish',
        showsFinishButton: true,
      },
      {
        runStatus: 'cancelled',
        connectionStatus: 'failed',
        heading: 'Setup Didn’t Finish',
        showsFinishButton: true,
      },
      {
        runStatus: 'completed',
        connectionStatus: null,
        heading: "You're All Set",
        showsFinishButton: false,
      },
    ] as const)(
      'shows the $runStatus heading when the agent is disconnected',
      async ({runStatus, connectionStatus, heading, showsFinishButton}) => {
        const run = AgenticProgressRunFixture({
          runStatus,
          stages: [
            {
              stage: 'connect_agent',
              status: connectionStatus,
              eventNote: null,
              extra: null,
            },
          ],
        });
        MockApiClient.addMockResponse({
          url: `/organizations/${scmOrganization.slug}/onboarding/agent/runs/${run.runId}/`,
          body: run,
        });

        renderOnboarding('welcome');
        expect(
          screen.getByRole('heading', {name: 'Code breaks. Fix it faster'})
        ).toBeInTheDocument();

        act(resolveAgenticRunRequest);

        expect(await screen.findByRole('heading', {name: heading})).toBeInTheDocument();
        expect(
          screen.queryByRole('heading', {name: 'Code breaks. Fix it faster'})
        ).not.toBeInTheDocument();
        expect(screen.queryByText('sntryh_****')).not.toBeInTheDocument();
        expect(screen.queryByRole('button', {name: "I'm finished"}) !== null).toBe(
          showsFinishButton
        );
      }
    );

    it('ends the flow on a completed agent run', async () => {
      const run = AgenticProgressRunFixture({
        runStatus: 'completed',
        stages: [{stage: 'connect_mcp', status: null, eventNote: null, extra: null}],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${scmOrganization.slug}/onboarding/agent/runs/${run.runId}/`,
        body: run,
      });

      const {router} = renderOnboarding('welcome');
      expect(screen.getByRole('button', {name: 'Skip setup'})).toBeInTheDocument();

      act(resolveAgenticRunRequest);

      expect(
        await screen.findByRole('heading', {name: "You're All Set"})
      ).toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Skip setup'})).not.toBeInTheDocument();
      expect(agenticRunRequestMock).toHaveBeenCalledTimes(1);
      expect(sessionStorage.getItem('onboarding')).not.toBeNull();

      await userEvent.click(screen.getByRole('button', {name: 'Go to Sentry'}));

      expect(router.location.pathname).toBe(
        `/organizations/${scmOrganization.slug}/issues/`
      );
      expect(router.location.query.referrer).toBe('onboarding-agent-setup-complete');
      expect(sessionStorage.getItem('onboarding')).toBeNull();
    });

    it('keeps the session when Go to Sentry opens in a new tab', async () => {
      const run = AgenticProgressRunFixture({
        runStatus: 'completed',
        stages: [{stage: 'connect_mcp', status: null, eventNote: null, extra: null}],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${scmOrganization.slug}/onboarding/agent/runs/${run.runId}/`,
        body: run,
      });

      renderOnboarding('welcome');
      act(resolveAgenticRunRequest);
      const goToSentry = await screen.findByRole('button', {name: 'Go to Sentry'});

      // jsdom can't open a new tab, so stop the link's default navigation. The
      // listener runs after the app's click handlers, so they still see the click.
      const preventNavigation = (event: MouseEvent) => event.preventDefault();
      document.addEventListener('click', preventNavigation);
      fireEvent.click(goToSentry, {metaKey: true});
      document.removeEventListener('click', preventNavigation);

      expect(sessionStorage.getItem('onboarding')).not.toBeNull();
    });

    it('starts one agent run for a session saved with an onboarding code', async () => {
      sessionStorage.setItem(
        'onboarding',
        JSON.stringify({
          agenticProgressClientRunId: 'stored-client-run',
          agenticProgressOnboardingCode: 'Lg1iSt2qeQ',
        })
      );

      renderOnboarding('welcome');
      act(resolveAgenticRunRequest);

      expect(await screen.findByText('Agent Connected')).toBeInTheDocument();
      expect(agenticRunRequestMock).toHaveBeenCalledTimes(1);
    });

    it('fires SCM welcome and agentic setup view events on welcome mount', () => {
      renderOnboarding('welcome');

      expect(trackAnalytics).toHaveBeenCalledWith(
        'onboarding.scm_welcome_step_viewed',
        expect.objectContaining({organization: scmOrganization})
      );
      expect(trackAnalytics).toHaveBeenCalledWith(
        'onboarding.scm_welcome_agentic_setup_viewed',
        expect.objectContaining({organization: scmOrganization})
      );
    });

    it('clears prior setup state when returning to the welcome step', async () => {
      // Returning to welcome restarts the flow, so nothing is carried over.
      sessionStorage.setItem(
        'onboarding',
        JSON.stringify({
          selectedPlatform: nextJsPlatform,
          selectedFeatures: [ProductSolution.ERROR_MONITORING],
          createdProject: {slug: 'javascript-nextjs'},
          agentSetupProjectBaseline: {
            organizationId: scmOrganization.id,
            projectIds: ['1'],
          },
        })
      );

      // Render the provider bare, like production does, so it hydrates from
      // sessionStorage. Seeding `initialContext` instead makes a session clear
      // restore that value rather than empty the context.
      renderOnboarding('welcome');

      await waitFor(() => {
        expect(JSON.parse(sessionStorage.getItem('onboarding') ?? '{}')).toEqual({
          agenticProgressClientRunId: expect.any(String),
        });
      });
    });

    it('goes straight to scm-connect when the agentic setup is off', async () => {
      const organization = OrganizationFixture({features: []});
      const {router} = renderFlow(organization, 'welcome');

      expect(trackAnalytics).not.toHaveBeenCalledWith(
        'onboarding.scm_welcome_agentic_setup_viewed',
        expect.anything()
      );

      await userEvent.click(screen.getByTestId('onboarding-welcome-start'));

      expect(await screen.findByText('GitHub')).toBeInTheDocument();
      expect(router.location.pathname).toContain('/scm-connect/');
    });

    it('fires scm_welcome_continue_clicked on browser setup click', async () => {
      renderOnboarding('welcome');

      await userEvent.click(await screen.findByRole('button', {name: /Set up manually/}));

      expect(trackAnalytics).toHaveBeenCalledWith(
        'onboarding.scm_welcome_continue_clicked',
        expect.objectContaining({organization: scmOrganization})
      );

      // Wait for scm-connect to render and its queries to resolve so the
      // mounted-effect fetches hit the mocked endpoints before afterEach
      // clears responses.
      expect(await screen.findByText('GitHub')).toBeInTheDocument();
    });

    it('auto-selects existing integration and shows connected view', async () => {
      MockApiClient.clearMockResponses();
      MockApiClient.addMockResponse({
        url: `/organizations/${scmOrganization.slug}/config/integrations/`,
        body: {providers: [githubProvider]},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${scmOrganization.slug}/integrations/`,
        body: [
          OrganizationIntegrationsFixture({
            id: '1',
            name: 'getsentry',
            domainName: 'github.com/getsentry',
            provider: {
              key: 'github',
              slug: 'github',
              name: 'GitHub',
              canAdd: true,
              canDisable: false,
              features: ['commits'],
              aspects: {},
            },
          }),
        ],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${scmOrganization.slug}/repos/`,
        body: [],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${scmOrganization.slug}/integrations/1/repos/`,
        body: {repos: []},
      });

      renderOnboarding('scm-connect');

      // Should auto-select the existing integration and show connected view
      expect(await screen.findByText('getsentry')).toBeInTheDocument();
    });

    it('continue without a repo advances to next step without skipping onboarding', async () => {
      const {router} = renderOnboarding('scm-connect');

      expect(await screen.findByText('Connect your code')).toBeInTheDocument();

      await userEvent.click(
        screen.getByRole('button', {name: 'Continue without a repo'})
      );

      await waitFor(() => {
        expect(router.location.pathname).toBe(
          `/onboarding/${scmOrganization.slug}/scm-platform-features/`
        );
      });
    });

    it('header skip button fires scm-connect analytics', async () => {
      renderOnboarding('scm-connect');

      await screen.findByText('Connect your code');

      const buttons = screen.getAllByRole('button', {name: 'Skip setup'});
      expect(buttons).toHaveLength(1);
      renderGlobalModal();
      await userEvent.click(buttons[0]!);

      expect(trackAnalytics).toHaveBeenCalledWith(
        'onboarding.scm_header_skip_clicked',
        expect.objectContaining({step: 'scm-connect'})
      );
    });

    it('hides the welcome footer skip button in favor of the header button', () => {
      renderOnboarding('welcome');

      const buttons = screen.getAllByRole('button', {name: 'Skip setup'});
      expect(buttons).toHaveLength(1);
    });

    it('opens setup docs with the selected products and returns to project creation on browser Back', async () => {
      ProjectsStore.loadInitialData([]);
      const controlOrganization = OrganizationFixture({features: []});
      const createdProject = ProjectFixture({
        platform: 'javascript-nextjs',
        slug: 'javascript-nextjs',
      });
      jest
        .spyOn(useRecentCreatedProjectHook, 'useRecentCreatedProject')
        .mockImplementation(() => ({
          project: createdProject,
          isProjectActive: false,
          isProjectUnavailable: false,
        }));
      MockApiClient.addMockResponse({
        url: `/organizations/${controlOrganization.slug}/`,
        body: controlOrganization,
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${controlOrganization.slug}/config/integrations/`,
        body: {providers: [githubProvider]},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${controlOrganization.slug}/integrations/`,
        body: [],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${controlOrganization.slug}/repos/`,
        body: [],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${controlOrganization.slug}/teams/`,
        body: [],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${controlOrganization.slug}/projects/`,
        body: [],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${controlOrganization.slug}/sdks/`,
        body: {},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${controlOrganization.slug}/sdk-defaults/`,
        body: {replaysSessionSampleRate: 0.1, replaysOnErrorSampleRate: 1},
      });
      MockApiClient.addMockResponse({
        url: `/projects/${controlOrganization.slug}/${createdProject.slug}/keys/`,
        body: [],
      });
      MockApiClient.addMockResponse({
        url: `/projects/${controlOrganization.slug}/${createdProject.slug}/issues/`,
        body: [],
      });
      MockApiClient.addMockResponse({
        url: `/projects/${controlOrganization.slug}/${createdProject.slug}/overview/`,
        body: createdProject,
      });
      const deleteRequest = MockApiClient.addMockResponse({
        url: `/projects/${controlOrganization.slug}/${createdProject.slug}/`,
        method: 'DELETE',
      });
      const createRequest = MockApiClient.addMockResponse({
        url: `/organizations/${controlOrganization.slug}/projects/`,
        method: 'POST',
        body: createdProject,
      });

      const {router} = render(
        <OnboardingContextProvider
          initialValue={{
            selectedPlatform: nextJsPlatform,
            selectedFeatures: [
              ProductSolution.ERROR_MONITORING,
              ProductSolution.SESSION_REPLAY,
            ],
          }}
        >
          <OnboardingWithoutContext />
        </OnboardingContextProvider>,
        {
          organization: controlOrganization,
          initialRouterConfig: {
            location: {
              pathname: `/onboarding/${controlOrganization.slug}/scm-platform-features/`,
            },
            route: '/onboarding/:orgId/:step/',
          },
        }
      );

      await waitFor(() => {
        expect(screen.getByRole('button', {name: 'Continue'})).toBeEnabled();
      });
      await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

      await waitFor(() => {
        expect(createRequest).toHaveBeenCalled();
      });
      await waitFor(() => {
        expect(router.location.pathname).toBe(
          `/onboarding/${controlOrganization.slug}/setup-docs/`
        );
      });
      expect(new URLSearchParams(router.location.search).getAll('product')).toEqual([
        ProductSolution.ERROR_MONITORING,
        ProductSolution.SESSION_REPLAY,
      ]);

      act(() => router.navigate(-1));
      await waitFor(() => {
        expect(router.location.pathname).toBe(
          `/onboarding/${controlOrganization.slug}/scm-platform-features/`
        );
      });
      expect(router.location.search).toBe('');
      expect(deleteRequest).toHaveBeenCalledTimes(1);
    });

    describe('global Skip exit destination', () => {
      // The skip button renders in the header on every step, so each one has
      // to leave the flow the same way: land on the issues stream and
      // leave no session behind for the next /onboarding visit to resume from.
      //
      // Note on the failure mode these lock in: under jsdom, reverting to
      // resetOnboarding fails the `setup-docs` case on the destination
      // assertion, because clearing state re-renders the step, flips
      // its validity guard and mounts a <Redirect> that beats the outbound
      // navigation. That sequence does not occur in a real browser, where the
      // click's state update and the router navigation land in one commit and
      // the step unmounts without re-rendering. The bug that is real there is
      // the session leak — see the unmount-in-same-commit test in
      // onboardingContext.spec.tsx, which reproduces it directly.
      it.each(['welcome', 'scm-connect', 'scm-platform-features'])(
        'skip from %s lands on the issues stream',
        async step => {
          sessionStorage.setItem(
            'onboarding',
            JSON.stringify({
              selectedPlatform: nextJsPlatform,
              selectedFeatures: [ProductSolution.ERROR_MONITORING],
              selectedRepository: RepositoryFixture(),
            })
          );

          const {router} = renderOnboarding(step);

          renderGlobalModal();
          await userEvent.click(screen.getByRole('button', {name: 'Skip setup'}));
          const dialog = within(screen.getByRole('dialog'));
          await userEvent.click(
            dialog.getByRole('button', {name: "I'll read the docs myself"})
          );

          await waitFor(() => {
            expect(router.location.pathname).toBe(
              `/organizations/${scmOrganization.slug}/issues/`
            );
          });
          expect(sessionStorage.getItem('onboarding')).toBeNull();
        }
      );

      it('skip from setup-docs lands on the issues stream', async () => {
        const nextJsProject = ProjectFixture({
          platform: 'javascript-nextjs',
          id: '2',
          slug: 'javascript-nextjs',
        });

        jest
          .spyOn(useRecentCreatedProjectHook, 'useRecentCreatedProject')
          .mockImplementation(() => ({
            project: nextJsProject,
            isProjectActive: true,
            isProjectUnavailable: false,
          }));

        MockApiClient.addMockResponse({
          url: `/organizations/${scmOrganization.slug}/sdks/`,
          body: {},
        });
        MockApiClient.addMockResponse({
          url: `/organizations/${scmOrganization.slug}/sdk-defaults/`,
          body: {replaysSessionSampleRate: 0.1, replaysOnErrorSampleRate: 1},
        });
        MockApiClient.addMockResponse({
          url: `/projects/${scmOrganization.slug}/${nextJsProject.slug}/keys/`,
          body: [ProjectKeysFixture()[0]],
        });
        MockApiClient.addMockResponse({
          url: `/projects/${scmOrganization.slug}/${nextJsProject.slug}/issues/`,
          body: [],
        });

        sessionStorage.setItem(
          'onboarding',
          JSON.stringify({
            selectedPlatform: nextJsPlatform,
            selectedFeatures: [ProductSolution.ERROR_MONITORING],
            createdProject: {slug: nextJsProject.slug},
          })
        );

        const {router} = renderOnboarding('setup-docs');

        renderGlobalModal();
        await userEvent.click(screen.getByRole('button', {name: 'Skip setup'}));
        const dialog = within(screen.getByRole('dialog'));
        await userEvent.click(
          dialog.getByRole('button', {name: "I'll read the docs myself"})
        );

        await waitFor(() => {
          expect(router.location.pathname).toBe(
            `/organizations/${scmOrganization.slug}/issues/`
          );
        });
        expect(router.location.query.referrer).toBe('onboarding-first-event-footer-skip');
        expect(sessionStorage.getItem('onboarding')).toBeNull();
      });
    });

    it('preserves SCM context when going back from setup-docs', async () => {
      const nextJsProject = ProjectFixture({
        platform: 'javascript-nextjs',
        id: '2',
        slug: 'javascript-nextjs',
      });

      jest
        .spyOn(useRecentCreatedProjectHook, 'useRecentCreatedProject')
        .mockImplementation(() => ({
          project: nextJsProject,
          isProjectActive: false,
          isProjectUnavailable: false,
        }));

      MockApiClient.addMockResponse({
        url: `/organizations/${scmOrganization.slug}/sdks/`,
        body: {},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${scmOrganization.slug}/sdk-defaults/`,
        body: {replaysSessionSampleRate: 0.1, replaysOnErrorSampleRate: 1},
      });
      MockApiClient.addMockResponse({
        url: `/projects/${scmOrganization.slug}/${nextJsProject.slug}/keys/`,
        body: [ProjectKeysFixture()[0]],
      });
      MockApiClient.addMockResponse({
        url: `/projects/${scmOrganization.slug}/${nextJsProject.slug}/issues/`,
        body: [],
      });

      const deleteProjectMock = MockApiClient.addMockResponse({
        url: `/projects/${scmOrganization.slug}/${nextJsProject.slug}/`,
        method: 'DELETE',
      });

      const initialContext = {
        selectedPlatform: nextJsPlatform,
        selectedFeatures: [ProductSolution.ERROR_MONITORING],
        createdProject: {slug: nextJsProject.slug},
      };

      // Seed sessionStorage directly so we can verify it's preserved after back
      sessionStorage.setItem('onboarding', JSON.stringify(initialContext));

      render(
        <OnboardingContextProvider initialValue={initialContext}>
          <OnboardingWithoutContext />
        </OnboardingContextProvider>,
        {
          organization: scmOrganization,
          initialRouterConfig: {
            location: {pathname: `/onboarding/${scmOrganization.slug}/setup-docs/`},
            route: '/onboarding/:orgId/:step/',
          },
        }
      );

      await userEvent.click(screen.getByRole('button', {name: 'Back'}));

      await waitFor(() => {
        expect(deleteProjectMock).toHaveBeenCalled();
      });

      // Context should be preserved — selectedPlatform should not be cleared
      const stored = JSON.parse(sessionStorage.getItem('onboarding') ?? '{}');
      expect(stored.selectedPlatform).toBeDefined();
      expect(stored.selectedFeatures).toBeDefined();
      // createdProject should be cleared so the user can re-create
      expect(stored.createdProject).toBeUndefined();
    });

    describe('setup-docs analytics', () => {
      afterEach(() => {
        jest.restoreAllMocks();
      });

      function renderSetupDocs(project: ReturnType<typeof ProjectFixture>) {
        jest
          .spyOn(useRecentCreatedProjectHook, 'useRecentCreatedProject')
          .mockImplementation(() => ({
            project,
            isProjectActive: false,
            isProjectUnavailable: false,
          }));

        MockApiClient.addMockResponse({
          url: `/organizations/${scmOrganization.slug}/sdks/`,
          body: {},
        });
        MockApiClient.addMockResponse({
          url: `/organizations/${scmOrganization.slug}/sdk-defaults/`,
          body: {replaysSessionSampleRate: 0.1, replaysOnErrorSampleRate: 1},
        });
        MockApiClient.addMockResponse({
          url: `/projects/${scmOrganization.slug}/${project.slug}/keys/`,
          body: [ProjectKeysFixture()[0]],
        });
        MockApiClient.addMockResponse({
          url: `/projects/${scmOrganization.slug}/${project.slug}/issues/`,
          body: [],
        });

        return render(
          <OnboardingContextProvider
            initialValue={{
              selectedPlatform: nextJsPlatform,
              createdProject: {slug: project.slug},
            }}
          >
            <OnboardingWithoutContext />
          </OnboardingContextProvider>,
          {
            organization: scmOrganization,
            initialRouterConfig: {
              location: {pathname: `/onboarding/${scmOrganization.slug}/setup-docs/`},
              route: '/onboarding/:orgId/:step/',
            },
          }
        );
      }

      it('fires scm_take_to_error_clicked on Take me to my error click', async () => {
        const project = ProjectFixture({
          platform: 'javascript-nextjs',
          slug: 'javascript-nextjs',
          firstEvent: '2026-04-21T00:00:00.000Z',
        });

        renderSetupDocs(project);

        await userEvent.click(
          await screen.findByRole('button', {name: 'Take me to my error'})
        );

        expect(trackAnalytics).toHaveBeenCalledWith(
          'onboarding.scm_take_to_error_clicked',
          expect.objectContaining({
            organization: scmOrganization,
            platform: 'javascript-nextjs',
          })
        );
        expect(trackAnalytics).not.toHaveBeenCalledWith(
          'growth.onboarding_take_to_error',
          expect.anything()
        );
      });
    });

    it('clears derived state but preserves integration and repo on repo change', () => {
      const initialContext = {
        selectedIntegration: OrganizationIntegrationsFixture({
          id: '1',
          provider: {
            key: 'github',
            slug: 'github',
            name: 'GitHub',
            canAdd: true,
            canDisable: false,
            features: ['commits'],
            aspects: {},
          },
        }),
        selectedRepository: RepositoryFixture({
          id: '42',
          name: 'getsentry/sentry',
          externalSlug: 'getsentry/sentry',
        }),
        selectedPlatform: nextJsPlatform,
        selectedFeatures: [ProductSolution.ERROR_MONITORING],
        createdProject: {slug: 'javascript-nextjs'},
      };

      sessionStorage.setItem('onboarding', JSON.stringify(initialContext));

      const {result} = renderHookWithProviders(() => useOnboardingContext(), {
        organization: scmOrganization,
        additionalWrapper: ({children}) => (
          <OnboardingContextProvider initialValue={initialContext}>
            {children}
          </OnboardingContextProvider>
        ),
      });

      act(() => {
        result.current.clearDerivedState();
      });

      const stored = JSON.parse(sessionStorage.getItem('onboarding') ?? '{}');
      // Derived state should be cleared
      expect(stored.selectedPlatform).toBeUndefined();
      expect(stored.selectedFeatures).toBeUndefined();
      expect(stored.createdProject).toBeUndefined();
      // Integration and repo should be preserved
      expect(stored.selectedIntegration).toBeDefined();
      expect(stored.selectedRepository).toBeDefined();
    });

    it('navigates back from scm-connect to welcome', async () => {
      const {router} = renderOnboarding('scm-connect');

      // Wait for the step to render
      await screen.findByText('Connect your code');

      await userEvent.click(screen.getByRole('button', {name: 'Back'}));

      await waitFor(() => {
        expect(router.location.pathname).toBe(
          `/onboarding/${scmOrganization.slug}/welcome/`
        );
      });
    });

    it('redirects the retired Project Details route to welcome', () => {
      const {router} = render(
        <OnboardingContextProvider>
          <OnboardingWithoutContext />
        </OnboardingContextProvider>,
        {
          organization: scmOrganization,
          initialRouterConfig: {
            location: {
              pathname: `/onboarding/${scmOrganization.slug}/scm-project-details/`,
            },
            route: '/onboarding/:orgId/:step/',
          },
        }
      );

      // The retired step must not render or strand a stale direct navigation.
      expect(router.location.pathname).toBe(
        `/onboarding/${scmOrganization.slug}/welcome/`
      );
    });
  });
});
