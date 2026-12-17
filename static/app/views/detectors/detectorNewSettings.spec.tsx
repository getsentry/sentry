import {AutomationFixture} from 'sentry-fixture/automations';
import {
  CronDetectorFixture,
  MetricDetectorFixture,
  PreprodDetectorFixture,
  UptimeDetectorFixture,
} from 'sentry-fixture/detectors';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {
  act,
  cleanup,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {OrganizationStore} from 'sentry/stores/organizationStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {DetectorType} from 'sentry/types/workflowEngine/detectors';

import {getDatasetConfig} from './datasetConfig/getDatasetConfig';
import {DetectorDataset} from './datasetConfig/types';
import DetectorNewSettings from './detectorNewSettings';

// The global synchronous debounce mock writes the URL draft on every field
// change, and each write re-renders the whole page. Tests that wait out the
// debounce use fake timers to step past it. Waiting for the page to load with
// findBy* under fake timers leaves state updates outside act(), so they either
// switch to fake timers after that or load the page by advancing the clock.
jest.unmock('@tanstack/react-pacer');

describe('DetectorEdit', () => {
  const organization = OrganizationFixture({features: ['visibility-explore-view']});
  const organizationWithMonitorDuplication = OrganizationFixture({
    ...organization,
    features: [...organization.features, 'monitor-duplication'],
  });
  const project = ProjectFixture({organization, environments: ['production']});
  const initialRouterConfig = {
    route: '/organizations/:orgId/monitors/new/settings/',
    location: {pathname: '/organizations/org-slug/monitors/new/settings/'},
  };

  function getDuplicateRouterConfig(detectorType: DetectorType, duplicateFrom: string) {
    return {
      ...initialRouterConfig,
      location: {
        ...initialRouterConfig.location,
        query: {detectorType, duplicateFrom, project: project.id},
      },
    };
  }

  beforeEach(() => {
    OrganizationStore.init();
    OrganizationStore.onUpdate(organization, {replace: true});
    ProjectsStore.loadInitialData([project]);

    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/members/`,
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/teams/`,
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-stats/`,
      body: {data: []},
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/recent-searches/`,
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/tags/`,
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/measurements-meta/`,
      body: {},
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/`,
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      body: [AutomationFixture({id: '100', name: 'Workflow foo'})],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      match: [MockApiClient.matchQuery({ids: []})],
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      match: [MockApiClient.matchQuery({ids: ['100']})],
      body: [AutomationFixture({id: '100', name: 'Workflow foo'})],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/recent-searches/',
      method: 'POST',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/monitors-schedule-window/`,
      body: {start: 1700000000, end: 1700000001},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/monitors-schedule-buckets/`,
      body: [],
    });
  });

  it('selects the first project when an invalid project is provided in the URL', async () => {
    render(<DetectorNewSettings />, {
      organization,
      initialRouterConfig: {
        ...initialRouterConfig,
        location: {
          ...initialRouterConfig.location,
          query: {detectorType: 'metric_issue', project: 'not-a-project-id'},
        },
      },
    });

    await screen.findByText('New Monitor');

    // Verify the project dropdown has the first project selected
    const projectSection = screen
      .getByText(/Choose the Project and Environment/)
      .closest('section')!;
    expect(within(projectSection).getByText(project.slug)).toBeInTheDocument();
  });

  it('allows a team admin to create a monitor for a writable project', async () => {
    const teamAdminOrganization = OrganizationFixture({
      ...organization,
      access: ['org:read', 'alerts:read'],
    });
    const readOnlyProject = ProjectFixture({
      id: '3',
      slug: 'read-only-project',
      organization: teamAdminOrganization,
      access: ['project:read', 'alerts:read'],
      isMember: true,
    });
    const writableProject = ProjectFixture({
      id: '4',
      slug: 'writable-project',
      organization: teamAdminOrganization,
      access: ['project:read', 'alerts:write'],
      isMember: true,
    });
    const otherWritableProject = ProjectFixture({
      id: '5',
      slug: 'other-writable-project',
      organization: teamAdminOrganization,
      access: ['project:read', 'alerts:write'],
      isMember: false,
    });
    ProjectsStore.loadInitialData([
      readOnlyProject,
      writableProject,
      otherWritableProject,
    ]);
    const mockCreateDetector = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/projects/${writableProject.id}/detectors/`,
      method: 'POST',
      body: MetricDetectorFixture({id: '123', projectId: writableProject.id}),
    });

    render(<DetectorNewSettings />, {
      organization: teamAdminOrganization,
      initialRouterConfig: {
        ...initialRouterConfig,
        location: {
          ...initialRouterConfig.location,
          query: {detectorType: 'metric_issue', project: readOnlyProject.id},
        },
      },
    });

    await screen.findByText('New Monitor');
    const projectSection = screen
      .getByText(/Choose the Project and Environment/)
      .closest('section')!;
    expect(within(projectSection).getByText(writableProject.slug)).toBeInTheDocument();

    await selectEvent.openMenu(screen.getByRole('combobox', {name: 'Select Project'}));
    expect(
      await screen.findByRole('option', {name: otherWritableProject.slug})
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('option', {name: readOnlyProject.slug})
    ).not.toBeInTheDocument();

    await userEvent.type(screen.getByRole('spinbutton', {name: 'High threshold'}), '100');
    await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

    await waitFor(() => expect(mockCreateDetector).toHaveBeenCalled());
  });

  it('shows a permission error when no project is writable', () => {
    const readOnlyOrganization = OrganizationFixture({
      ...organization,
      access: ['org:read', 'alerts:read'],
    });
    ProjectsStore.loadInitialData([
      ProjectFixture({
        organization: readOnlyOrganization,
        access: ['project:read', 'alerts:read'],
      }),
    ]);

    render(<DetectorNewSettings />, {
      organization: readOnlyOrganization,
      initialRouterConfig: {
        ...initialRouterConfig,
        location: {
          ...initialRouterConfig.location,
          query: {detectorType: 'metric_issue'},
        },
      },
    });

    expect(
      screen.getByText(/You do not have permission to create monitors/)
    ).toBeInTheDocument();
  });

  describe('Duplicate Detector', () => {
    it('rejects duplication when the feature is disabled', () => {
      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: getDuplicateRouterConfig('metric_issue', 'source-detector'),
      });

      expect(screen.getByText('This monitor cannot be duplicated.')).toBeVisible();
    });

    it('rejects mobile build duplication when mobile build monitors are disabled', () => {
      render(<DetectorNewSettings />, {
        organization: organizationWithMonitorDuplication,
        initialRouterConfig: getDuplicateRouterConfig(
          'preprod_size_analysis',
          'source-mobile-build'
        ),
      });

      expect(screen.getByText('This monitor cannot be duplicated.')).toBeVisible();
    });

    it('prefills and creates a metric detector copy', async () => {
      const sourceDetector = MetricDetectorFixture({
        id: 'source-detector',
        name: 'Checkout failures',
        projectId: project.id,
        description: 'Detects checkout failures',
        workflowIds: ['100'],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/${sourceDetector.id}/`,
        body: sourceDetector,
      });
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: 'copied-detector'}),
      });

      const {router} = render(<DetectorNewSettings />, {
        organization: organizationWithMonitorDuplication,
        initialRouterConfig: getDuplicateRouterConfig(
          sourceDetector.type,
          sourceDetector.id
        ),
      });

      expect(
        await screen.findByRole('heading', {name: 'Checkout failures (Copy)'})
      ).toBeInTheDocument();
      expect(screen.getByRole('textbox', {name: 'description'})).toHaveValue(
        'Detects checkout failures'
      );
      expect(screen.getByRole('button', {name: 'Cancel'})).toHaveAttribute(
        'href',
        `/organizations/${organization.slug}/monitors/${sourceDetector.id}/`
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({
              name: 'Checkout failures (Copy)',
              description: 'Detects checkout failures',
              projectId: project.id,
              type: 'metric_issue',
              workflowIds: ['100'],
            }),
          })
        );
      });
      expect(router.location.pathname).toBe(
        `/organizations/${organization.slug}/monitors/copied-detector/`
      );
    });

    it('prefills a cron detector copy, including its schedule', async () => {
      const sourceDetector = CronDetectorFixture({
        id: 'source-cron',
        name: 'Nightly cleanup',
        projectId: project.id,
        workflowIds: ['100'],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/${sourceDetector.id}/`,
        body: sourceDetector,
      });
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: CronDetectorFixture({id: 'copied-cron'}),
      });

      render(<DetectorNewSettings />, {
        organization: organizationWithMonitorDuplication,
        initialRouterConfig: getDuplicateRouterConfig(
          sourceDetector.type,
          sourceDetector.id
        ),
      });

      expect(
        await screen.findByRole('heading', {name: 'Nightly cleanup (Copy)'})
      ).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({
              name: 'Nightly cleanup (Copy)',
              workflowIds: ['100'],
              dataSources: [
                expect.objectContaining({
                  name: 'Nightly cleanup (Copy)',
                  config: expect.objectContaining({
                    schedule: '0 0 * * *',
                    schedule_type: 'crontab',
                  }),
                }),
              ],
            }),
          })
        );
      });
    });

    it('prefills and creates an uptime detector copy', async () => {
      const sourceDetector = UptimeDetectorFixture({
        id: 'source-uptime',
        name: 'Checkout uptime',
        projectId: project.id,
        workflowIds: ['100'],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/${sourceDetector.id}/`,
        body: sourceDetector,
      });
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: UptimeDetectorFixture({id: 'copied-uptime'}),
      });

      render(<DetectorNewSettings />, {
        organization: organizationWithMonitorDuplication,
        initialRouterConfig: getDuplicateRouterConfig(
          sourceDetector.type,
          sourceDetector.id
        ),
      });

      expect(
        await screen.findByRole('heading', {name: 'Checkout uptime (Copy)'})
      ).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({
              name: 'Checkout uptime (Copy)',
              type: 'uptime_domain_failure',
              workflowIds: ['100'],
              dataSources: [expect.objectContaining({url: 'https://example.com'})],
              config: expect.objectContaining({environment: 'production'}),
            }),
          })
        );
      });
    });

    it('prefills and creates a mobile build detector copy', async () => {
      const sourceDetector = PreprodDetectorFixture({
        id: 'source-mobile-build',
        name: 'iOS download size',
        projectId: project.id,
        workflowIds: ['100'],
        config: {measurement: 'download_size', thresholdType: 'relative_diff'},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/${sourceDetector.id}/`,
        body: sourceDetector,
      });
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: PreprodDetectorFixture({id: 'copied-mobile-build'}),
      });

      render(<DetectorNewSettings />, {
        organization: OrganizationFixture({
          ...organizationWithMonitorDuplication,
          features: [
            ...organizationWithMonitorDuplication.features,
            'preprod-size-monitors-frontend',
          ],
        }),
        initialRouterConfig: getDuplicateRouterConfig(
          sourceDetector.type,
          sourceDetector.id
        ),
      });

      expect(
        await screen.findByRole('heading', {name: 'iOS download size (Copy)'})
      ).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({
              name: 'iOS download size (Copy)',
              type: 'preprod_size_analysis',
              workflowIds: ['100'],
              config: expect.objectContaining({
                measurement: 'download_size',
                thresholdType: 'relative_diff',
              }),
            }),
          })
        );
      });
    });

    it('keeps the source headers when reopening an edited uptime copy', async () => {
      const sourceDetector = UptimeDetectorFixture({
        id: 'source-uptime',
        projectId: project.id,
      });
      const sourceDataSource = sourceDetector.dataSources[0];
      sourceDataSource.queryObj.headers = [['Authorization', 'Bearer secret']];
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/${sourceDetector.id}/`,
        body: sourceDetector,
      });
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: UptimeDetectorFixture({id: 'copied-uptime'}),
      });
      const duplicateRouterConfig = getDuplicateRouterConfig(
        sourceDetector.type,
        sourceDetector.id
      );

      render(<DetectorNewSettings />, {
        organization: organizationWithMonitorDuplication,
        initialRouterConfig: {
          ...duplicateRouterConfig,
          location: {
            ...duplicateRouterConfig.location,
            query: {
              ...duplicateRouterConfig.location.query,
              draft: JSON.stringify({name: 'Edited copy'}),
            },
          },
        },
      });

      await userEvent.click(await screen.findByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({
            data: expect.objectContaining({
              name: 'Edited copy',
              dataSources: [
                expect.objectContaining({headers: [['Authorization', 'Bearer secret']]}),
              ],
            }),
          })
        );
      });
    });

    it.each([
      [
        'another host',
        {url: 'https://attacker.example/collect'},
        'https://attacker.example/collect',
        [],
      ],
      [
        'another path',
        {url: 'https://example.com/v1/projects/prod'},
        'https://example.com/v1/projects/prod',
        [],
      ],
      ['another method', {method: 'DELETE'}, 'https://example.com', []],
      ['another project', {projectId: '999'}, 'https://example.com', []],
      [
        'a URL with credentials',
        {url: 'https://user:pass@attacker.example'},
        'https://example.com',
        [['Authorization', 'Bearer secret']],
      ],
      [
        'the same request',
        {url: 'https://example.com', method: 'GET'},
        'https://example.com',
        [['Authorization', 'Bearer secret']],
      ],
    ])(
      'only keeps the source headers when an uptime copy draft sets %s',
      async (_, draftRequest, expectedUrl, expectedHeaders) => {
        const sourceDetector = UptimeDetectorFixture({
          id: 'source-uptime',
          projectId: project.id,
        });
        sourceDetector.dataSources[0].queryObj.headers = [
          ['Authorization', 'Bearer secret'],
        ];
        MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/detectors/${sourceDetector.id}/`,
          body: sourceDetector,
        });
        const mockCreateDetector = MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
          method: 'POST',
          body: UptimeDetectorFixture({id: 'copied-uptime'}),
        });
        const duplicateRouterConfig = getDuplicateRouterConfig(
          sourceDetector.type,
          sourceDetector.id
        );

        render(<DetectorNewSettings />, {
          organization: organizationWithMonitorDuplication,
          initialRouterConfig: {
            ...duplicateRouterConfig,
            location: {
              ...duplicateRouterConfig.location,
              query: {
                ...duplicateRouterConfig.location.query,
                draft: JSON.stringify({name: 'Edited copy', ...draftRequest}),
              },
            },
          },
        });

        await userEvent.click(
          await screen.findByRole('button', {name: 'Create Monitor'})
        );

        await waitFor(() => {
          expect(mockCreateDetector).toHaveBeenCalledWith(
            expect.any(String),
            expect.objectContaining({
              data: expect.objectContaining({
                dataSources: [
                  expect.objectContaining({headers: expectedHeaders, url: expectedUrl}),
                ],
              }),
            })
          );
        });
      }
    );

    it('keeps the draft project when reopening an uptime copy moved to another project', async () => {
      const otherProject = ProjectFixture({id: '3', slug: 'other-project'});
      ProjectsStore.loadInitialData([project, otherProject]);
      const sourceDetector = UptimeDetectorFixture({
        id: 'source-uptime',
        projectId: project.id,
      });
      sourceDetector.dataSources[0].queryObj.headers = [
        ['Authorization', 'Bearer secret'],
      ];
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/${sourceDetector.id}/`,
        body: sourceDetector,
      });
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${otherProject.id}/detectors/`,
        method: 'POST',
        body: UptimeDetectorFixture({id: 'copied-uptime'}),
      });
      const duplicateRouterConfig = getDuplicateRouterConfig(
        sourceDetector.type,
        sourceDetector.id
      );

      render(<DetectorNewSettings />, {
        organization: organizationWithMonitorDuplication,
        initialRouterConfig: {
          ...duplicateRouterConfig,
          location: {
            ...duplicateRouterConfig.location,
            query: {
              ...duplicateRouterConfig.location.query,
              draft: JSON.stringify({name: 'Moved copy', projectId: otherProject.id}),
            },
          },
        },
      });

      await userEvent.click(await screen.findByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/projects/${otherProject.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({
              projectId: otherProject.id,
              dataSources: [expect.objectContaining({headers: []})],
            }),
          })
        );
      });
    });

    it('opens an uptime draft when its duplicated monitor cannot be loaded', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/missing-uptime/`,
        statusCode: 404,
        body: {},
      });
      const duplicateRouterConfig = getDuplicateRouterConfig(
        'uptime_domain_failure',
        'missing-uptime'
      );

      render(<DetectorNewSettings />, {
        organization: organizationWithMonitorDuplication,
        initialRouterConfig: {
          ...duplicateRouterConfig,
          location: {
            ...duplicateRouterConfig.location,
            query: {
              ...duplicateRouterConfig.location.query,
              draft: JSON.stringify({
                name: 'Shared copy',
                url: 'https://shared.example.com',
              }),
            },
          },
        },
      });

      expect(await screen.findByRole('textbox', {name: 'URL'})).toHaveValue(
        'https://shared.example.com'
      );
      expect(
        screen.queryByText('The monitor to duplicate could not be loaded.')
      ).not.toBeInTheDocument();
    });

    it('rejects a source monitor whose type does not match the create form', async () => {
      const sourceDetector = CronDetectorFixture({id: 'source-cron'});
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/${sourceDetector.id}/`,
        body: sourceDetector,
      });

      render(<DetectorNewSettings />, {
        organization: organizationWithMonitorDuplication,
        initialRouterConfig: getDuplicateRouterConfig('metric_issue', sourceDetector.id),
      });

      expect(await screen.findByText('This monitor cannot be duplicated.')).toBeVisible();
    });
  });

  describe('Metric Detector', () => {
    const metricRouterConfig = {
      ...initialRouterConfig,
      location: {
        ...initialRouterConfig.location,
        query: {detectorType: 'metric_issue', project: project.id},
      },
    };

    it('auto-generates name', async () => {
      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: metricRouterConfig,
      });
      await screen.findByText('New Monitor');

      // Enter threshold value
      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'High threshold'}),
        '100'
      );

      // Name should be auto-generated from defaults (Errors + count())
      expect(await screen.findByTestId('editable-text-label')).toHaveTextContent(
        'Number of errors above 100 over past 1 hour'
      );

      // Switch to spans dataset to access span aggregates
      await userEvent.click(screen.getByText('Errors'));
      await userEvent.click(await screen.findByRole('option', {name: 'Spans'}));

      // Change aggregate from count() to p75(span.duration)
      await userEvent.click(screen.getByRole('button', {name: 'count'}));
      await userEvent.click(await screen.findByRole('option', {name: 'p75'}));

      await waitFor(() => {
        expect(screen.getByTestId('editable-text-label')).toHaveTextContent(
          'p75(span.duration) above 100ms over past 1 hour'
        );
      });

      // Change dataset from Spans to Errors
      await userEvent.click(screen.getByText('Spans'));
      await userEvent.click(await screen.findByRole('option', {name: 'Errors'}));

      await waitFor(() => {
        expect(screen.getByTestId('editable-text-label')).toHaveTextContent(
          'Number of errors above 100 over past 1 hour'
        );
      });

      // Change interval from 1 hour to 4 hours
      await userEvent.click(screen.getByText('1 hour'));
      await userEvent.click(screen.getByRole('option', {name: '4 hours'}));

      await waitFor(() => {
        expect(screen.getByTestId('editable-text-label')).toHaveTextContent(
          'Number of errors above 100 over past 4 hours'
        );
      });
    });

    it('can submit a new metric detector', async () => {
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: '123'}),
      });

      const {router} = render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: metricRouterConfig,
      });

      const title = await screen.findByText('New Monitor');
      await userEvent.click(title);
      await userEvent.keyboard('Foo{enter}');

      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'High threshold'}),
        '100'
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({
              name: 'Foo',
              type: 'metric_issue',
              projectId: project.id,
              owner: null,
              workflowIds: [],
              conditionGroup: {
                conditions: [
                  {comparison: 100, conditionResult: 75, type: 'gt'},
                  {comparison: 100, conditionResult: 0, type: 'lte'},
                ],
                logicType: 'any',
              },
              config: {detectionType: 'static'},
              dataSources: [
                {
                  aggregate: 'count()',
                  dataset: 'events',
                  eventTypes: ['default', 'error'],
                  query: 'is:unresolved',
                  queryType: 0,
                  timeWindow: 3600,
                  environment: null,
                },
              ],
            }),
          })
        );
      });

      // Should navigate to the new monitor page
      await waitFor(() => {
        expect(router.location.pathname).toBe(
          `/organizations/${organization.slug}/monitors/123/`
        );
      });
    });

    it('prefills form when selecting a template', async () => {
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: '123'}),
      });

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: metricRouterConfig,
      });

      await screen.findByText('New Monitor');

      await userEvent.click(screen.getByTestId('template-selector'));
      await userEvent.click(
        await screen.findByRole('option', {name: 'Number of Errors'})
      );

      // Verify form fields are pre-filled with template values
      await waitFor(() => {
        expect(screen.getByText('Errors')).toBeInTheDocument();
      });

      // Set threshold and submit
      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'High threshold'}),
        '50'
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({
              type: 'metric_issue',
              dataSources: [
                expect.objectContaining({
                  aggregate: 'count()',
                  dataset: 'events',
                  environment: null,
                  eventTypes: expect.arrayContaining(['error', 'default']),
                  query: 'is:unresolved',
                  queryType: 0,
                  timeWindow: 3600,
                }),
              ],
            }),
          })
        );
      });
    });

    it('prefills from URL query params and submits', async () => {
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: '123'}),
      });

      const prefilledRouterConfig = {
        ...metricRouterConfig,
        location: {
          ...metricRouterConfig.location,
          query: {
            ...metricRouterConfig.location.query,
            dataset: 'errors',
            aggregate: 'count_unique(user)',
            query: 'event.type:error',
            environment: 'prod',
          },
        },
      };

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: prefilledRouterConfig,
      });

      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'High threshold'}),
        '100'
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({
              name: 'Users experiencing errors above 100 over past 1 hour',
              type: 'metric_issue',
              projectId: project.id,
              owner: null,
              workflowIds: [],
              conditionGroup: {
                conditions: [
                  {comparison: 100, conditionResult: 75, type: 'gt'},
                  {comparison: 100, conditionResult: 0, type: 'lte'},
                ],
                logicType: 'any',
              },
              config: {detectionType: 'static'},
              dataSources: [
                {
                  aggregate: 'count_unique(tags[sentry:user])',
                  dataset: 'events',
                  environment: 'prod',
                  eventTypes: ['error'],
                  query: '',
                  queryType: 0,
                  timeWindow: 3600,
                },
              ],
            }),
          })
        );
      });
    }, 10000);

    it('can submit a new metric detector with event.type:error', async () => {
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: '123'}),
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/tags/event.type/values/`,
        body: [{name: 'error'}, {name: 'default'}],
      });

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: metricRouterConfig,
      });

      const title = await screen.findByText('New Monitor');
      await userEvent.click(title);
      await userEvent.keyboard('Foo{enter}');

      const description = screen.getByRole('textbox', {name: 'description'});
      await userEvent.click(description);
      await userEvent.paste('This is my metric monitor description');

      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'High threshold'}),
        '100'
      );

      await userEvent.click(screen.getByTestId('query-builder-input'));
      await userEvent.paste(
        // Filter to a specific event type
        'event.type:error'
      );

      await userEvent.click(screen.getByText('Create Monitor'));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({
              conditionGroup: {
                conditions: [
                  {comparison: 100, conditionResult: 75, type: 'gt'},
                  {comparison: 100, conditionResult: 0, type: 'lte'},
                ],
                logicType: 'any',
              },
              config: {detectionType: 'static'},
              dataSources: [
                {
                  aggregate: 'count()',
                  dataset: 'events',
                  environment: null,
                  // Event type has moved from the query to the eventTypes field
                  eventTypes: ['error'],
                  query: 'is:unresolved',
                  queryType: 0,
                  timeWindow: 3600,
                },
              ],
              name: 'Foo',
              description: 'This is my metric monitor description',
              owner: null,
              projectId: '2',
              type: 'metric_issue',
              workflowIds: [],
            }),
          })
        );
      });
    }, 10_000);

    it('submits manual resolution threshold when selected', async () => {
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: '321'}),
      });

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: metricRouterConfig,
      });

      // Set initial trigger threshold
      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'High threshold'}),
        '100'
      );

      // Enable custom resolution and set resolution threshold
      await userEvent.click(screen.getByText('Custom').closest('label')!);
      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'Resolution threshold'}),
        '80'
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalled();
      });

      expect(mockCreateDetector).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        expect.objectContaining({
          data: expect.objectContaining({
            type: 'metric_issue',
            conditionGroup: {
              logicType: 'any',
              conditions: [
                // Main trigger condition at HIGH
                {comparison: 100, conditionResult: 75, type: 'gt'},
                // Manual resolution condition at OK
                {comparison: 80, conditionResult: 0, type: 'lte'},
              ],
            },
          }),
        })
      );
    });

    it('uses medium threshold for default resolution when both high and medium are set', async () => {
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: '789'}),
      });

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: metricRouterConfig,
      });

      // Set High threshold to 100
      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'High threshold'}),
        '100'
      );

      // Set Medium threshold to 50
      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'Medium threshold'}),
        '50'
      );

      // Don't select Custom - should use default resolution (which should use MEDIUM)
      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalled();
      });

      expect(mockCreateDetector).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        expect.objectContaining({
          data: expect.objectContaining({
            type: 'metric_issue',
            conditionGroup: {
              logicType: 'any',
              conditions: [
                // High priority condition
                {comparison: 100, conditionResult: 75, type: 'gt'},
                // Medium priority condition
                {comparison: 50, conditionResult: 50, type: 'gt'},
                // Default resolution condition uses MEDIUM threshold (50) with swapped operator
                {comparison: 50, conditionResult: 0, type: 'lte'},
              ],
            },
          }),
        })
      );
    });

    it('hides transactions dataset for new detectors', async () => {
      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: metricRouterConfig,
      });

      // Open dataset dropdown
      await userEvent.click(screen.getByText('Errors'));

      // Verify transactions option is not available for new detectors
      expect(
        screen.queryByRole('menuitemradio', {name: 'Transactions'})
      ).not.toBeInTheDocument();

      // Verify other datasets are still available
      expect(screen.getByRole('option', {name: 'Errors'})).toBeInTheDocument();
      expect(screen.getByRole('option', {name: 'Spans'})).toBeInTheDocument();
      expect(screen.getByRole('option', {name: 'Releases'})).toBeInTheDocument();
    });

    it('creates detector with dynamic detection and no resolution thresholds', async () => {
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: '456'}),
      });

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: metricRouterConfig,
      });

      const title = await screen.findByText('New Monitor');
      await userEvent.click(title);
      await userEvent.keyboard('Dynamic{enter}');

      // Select dynamic detection type
      await userEvent.click(screen.getByRole('radio', {name: 'Dynamic'}));

      // Set sensitivity to High
      await userEvent.click(
        screen.getByRole('combobox', {name: 'Level of responsiveness'})
      );
      await userEvent.click(await screen.findByRole('option', {name: 'High'}));

      // Set threshold type to Above
      await userEvent.click(
        screen.getByRole('combobox', {name: 'Direction of anomaly movement'})
      );
      await userEvent.click(await screen.findByRole('option', {name: 'Above'}));

      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({
              name: 'Dynamic',
              type: 'metric_issue',
              projectId: project.id,
              owner: null,
              workflowIds: [],
              // Dynamic detection should have anomaly detection condition
              conditionGroup: {
                conditions: [
                  {
                    type: 'anomaly_detection',
                    comparison: {
                      sensitivity: 'high',
                      seasonality: 'auto',
                      thresholdType: 0,
                    },
                    conditionResult: 75,
                  },
                ],
                logicType: 'any',
              },
              config: {detectionType: 'dynamic'},
              dataSources: [
                {
                  aggregate: 'count()',
                  dataset: 'events',
                  eventTypes: ['default', 'error'],
                  query: 'is:unresolved',
                  queryType: 0,
                  timeWindow: 3600,
                  environment: null,
                },
              ],
            }),
          })
        );
      });
    });

    it('can submit a new metric detector with apdex aggregate', async () => {
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: '789'}),
      });

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: metricRouterConfig,
      });

      const title = await screen.findByText('New Monitor');
      await userEvent.click(title);
      await userEvent.keyboard('Apdex{enter}');

      // Switch to Spans dataset to access apdex aggregate
      await userEvent.click(screen.getByText('Errors'));
      await userEvent.click(await screen.findByRole('option', {name: 'Spans'}));

      // Change aggregate from count to apdex
      await userEvent.click(screen.getByRole('button', {name: 'count'}));
      await userEvent.click(await screen.findByRole('option', {name: 'apdex'}));

      // Change to apdex(100)
      await userEvent.clear(screen.getByPlaceholderText('300'));
      await userEvent.type(screen.getByPlaceholderText('300'), '100');

      // Set the high threshold for alerting
      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'High threshold'}),
        '100'
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({
              name: 'Apdex',
              type: 'metric_issue',
              projectId: project.id,
              owner: null,
              workflowIds: [],
              conditionGroup: {
                conditions: [
                  {comparison: 100, conditionResult: 75, type: 'gt'},
                  {comparison: 100, conditionResult: 0, type: 'lte'},
                ],
                logicType: 'any',
              },
              config: {detectionType: 'static'},
              dataSources: [
                {
                  aggregate: 'apdex(span.duration,100)',
                  dataset: 'events_analytics_platform',
                  eventTypes: ['trace_item_span'],
                  query: '',
                  queryType: 1,
                  timeWindow: 3600,
                  environment: null,
                },
              ],
            }),
          })
        );
      });
    });
  });

  describe('Metric Detector with span equations', () => {
    const metricRouterConfig = {
      ...initialRouterConfig,
      location: {
        ...initialRouterConfig.location,
        query: {detectorType: 'metric_issue', project: project.id},
      },
    };

    it('does not offer equations without the spans-monitor-equations flag', async () => {
      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: metricRouterConfig,
      });
      await screen.findByText('New Monitor');

      await userEvent.click(screen.getByText('Errors'));
      await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Spans'}));

      expect(screen.queryByRole('radio', {name: 'Equation'})).not.toBeInTheDocument();
    });

    it('switches a span monitor to an equation and submits it', async () => {
      const organizationWithEquations = OrganizationFixture({
        ...organization,
        features: [...organization.features, 'spans-monitor-equations'],
      });
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: '123'}),
      });

      render(<DetectorNewSettings />, {
        organization: organizationWithEquations,
        initialRouterConfig: metricRouterConfig,
      });
      await screen.findByText('New Monitor');

      await userEvent.click(screen.getByText('Errors'));
      await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Spans'}));

      await userEvent.click(screen.getByRole('radio', {name: 'Equation'}));
      expect(screen.getByRole('radio', {name: 'Equation'})).toBeChecked();
      expect(screen.queryByRole('button', {name: 'count'})).not.toBeInTheDocument();

      const trailingTerm = screen.getAllByRole('combobox', {name: 'Add a term'}).at(-1)!;
      await userEvent.click(trailingTerm);
      await userEvent.type(trailingTerm, '* 2 ');
      await userEvent.keyboard('{Escape}');

      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'High threshold'}),
        '100'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({
              dataSources: [
                expect.objectContaining({
                  aggregate: 'equation|count(span.duration) * 2',
                  dataset: 'events_analytics_platform',
                  eventTypes: ['trace_item_span'],
                }),
              ],
            }),
          })
        );
      });
    });

    it('saves a function after switching a span equation back to Function', async () => {
      const organizationWithEquations = OrganizationFixture({
        ...organization,
        features: [...organization.features, 'spans-monitor-equations'],
      });
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: '123'}),
      });

      render(<DetectorNewSettings />, {
        organization: organizationWithEquations,
        initialRouterConfig: metricRouterConfig,
      });
      await screen.findByText('New Monitor');

      await userEvent.click(screen.getByText('Errors'));
      await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Spans'}));

      await userEvent.click(screen.getByRole('radio', {name: 'Equation'}));
      await userEvent.click(screen.getByRole('radio', {name: 'Function'}));
      expect(screen.getByRole('radio', {name: 'Function'})).toBeChecked();
      expect(screen.getByRole('button', {name: 'count'})).toBeInTheDocument();

      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'High threshold'}),
        '100'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({
              dataSources: [expect.objectContaining({aggregate: 'count(span.duration)'})],
            }),
          })
        );
      });
    });
  });

  describe('Metric Detector URL draft', () => {
    const newMetricQuery = {detectorType: 'metric_issue', project: project.id};

    function getRouterConfig(query: Record<string, string>) {
      return {...initialRouterConfig, location: {...initialRouterConfig.location, query}};
    }

    function getDraft(router: {location: {query: Record<string, unknown>}}) {
      const draft = router.location.query.draft;
      return typeof draft === 'string' ? JSON.parse(draft) : undefined;
    }

    describe('with fake timers', () => {
      afterEach(() => {
        try {
          cleanup();
          act(() => jest.runOnlyPendingTimers());
        } finally {
          jest.useRealTimers();
        }
      });

      it('writes edits to the URL draft when a field changes', async () => {
        const {router} = render(<DetectorNewSettings />, {
          organization,
          initialRouterConfig: getRouterConfig({
            ...newMetricQuery,
            dataset: 'errors',
            aggregate: 'count()',
          }),
        });

        const threshold = await screen.findByRole('spinbutton', {name: 'High threshold'});
        jest.useFakeTimers();
        const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
        await user.type(threshold, '100');

        await waitFor(() => {
          expect(getDraft(router)).toEqual(
            expect.objectContaining({
              aggregateFunction: 'count()',
              dataset: 'errors',
              highThreshold: '100',
              projectId: project.id,
            })
          );
        });
        expect(getDraft(router)).not.toHaveProperty('name');
      });

      it('keeps a typed name in the URL draft', async () => {
        const {router} = render(<DetectorNewSettings />, {
          organization,
          initialRouterConfig: getRouterConfig(newMetricQuery),
        });

        const nameLabel = await screen.findByTestId('editable-text-label');
        jest.useFakeTimers();
        const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
        await user.click(nameLabel);
        await user.clear(screen.getByRole('textbox', {name: 'Monitor Name'}));
        await user.type(
          screen.getByRole('textbox', {name: 'Monitor Name'}),
          'Typed name'
        );
        await user.keyboard('{Enter}');

        await waitFor(() => {
          expect(getDraft(router)).toEqual(expect.objectContaining({name: 'Typed name'}));
        });
      });

      it('does not write a draft when nothing has changed', async () => {
        // Fake from the start, to also catch a write scheduled while the page loads.
        jest.useFakeTimers();
        const {router} = render(<DetectorNewSettings />, {
          organization,
          initialRouterConfig: getRouterConfig(newMetricQuery),
        });

        await act(() => jest.advanceTimersByTimeAsync(0));
        expect(
          screen.getByRole('spinbutton', {name: 'High threshold'})
        ).toBeInTheDocument();
        // Past the debounce and the URL update, which runs a few milliseconds later.
        await act(() => jest.advanceTimersByTimeAsync(500));

        expect(router.location.query.draft).toBeUndefined();
      });
    });

    it('does not load the duplicated monitor when the URL has a draft', async () => {
      const sourceRequest = MockApiClient.addMockResponse({
        url: `/organizations/${organizationWithMonitorDuplication.slug}/detectors/1/`,
        body: MetricDetectorFixture({id: '1'}),
      });

      render(<DetectorNewSettings />, {
        organization: organizationWithMonitorDuplication,
        initialRouterConfig: getRouterConfig({
          detectorType: 'metric_issue',
          draft: JSON.stringify({highThreshold: '75'}),
          duplicateFrom: '1',
        }),
      });

      expect(await screen.findByRole('spinbutton', {name: 'High threshold'})).toHaveValue(
        75
      );
      expect(sourceRequest).not.toHaveBeenCalled();
    });

    it('prefills from the URL draft and submits', async () => {
      const createDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: '123'}),
      });

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: getRouterConfig({
          detectorType: 'metric_issue',
          draft: JSON.stringify({
            aggregateFunction: 'count_unique(user)',
            dataset: 'errors',
            environment: 'production',
            highThreshold: '250',
            name: 'Shared monitor',
            projectId: project.id,
            query: '',
          }),
        }),
      });

      expect(await screen.findByRole('spinbutton', {name: 'High threshold'})).toHaveValue(
        250
      );
      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(createDetector).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({
            data: expect.objectContaining({
              name: 'Shared monitor',
              conditionGroup: expect.objectContaining({
                conditions: expect.arrayContaining([
                  expect.objectContaining({comparison: 250, type: 'gt'}),
                ]),
              }),
              dataSources: [
                expect.objectContaining({
                  aggregate: 'count_unique(tags[sentry:user])',
                  environment: 'production',
                }),
              ],
            }),
          })
        );
      });
    }, 10000);

    it('creates a monitor on the results of the classifier in the draft', async () => {
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: '123'}),
      });

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: getRouterConfig({
          detectorType: 'metric_issue',
          draft: JSON.stringify({
            aggregateFunction: 'count_unique(gen_ai.conversation.id)',
            classifierId: 10,
            dataset: 'classifiers',
            name: 'User frustration: too many matches',
            projectId: project.id,
            query: 'tags[sentry.enrichment.user_frustration,number]:>=0.8',
          }),
        }),
      });

      await userEvent.click(await screen.findByLabelText('Interval'));
      await userEvent.click(screen.getByRole('option', {name: '4 hours'}));
      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'High threshold'}),
        '25'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => expect(mockCreateDetector).toHaveBeenCalled());
      expect(mockCreateDetector.mock.calls[0][1].data).toMatchObject({
        name: 'User frustration: too many matches',
        config: {classifierId: 10, detectionType: 'static'},
        conditionGroup: {conditions: [{comparison: 25}, {comparison: 25}]},
        dataSources: [
          {
            aggregate: 'count_unique(gen_ai.conversation.id)',
            dataset: 'events_analytics_platform',
            eventTypes: ['trace_item_enrichment'],
            query: 'tags[sentry.enrichment.user_frustration,number]:>=0.8',
            timeWindow: 4 * 60 * 60,
          },
        ],
      });
    });

    it('falls back to a writable project when the draft project is not writable', async () => {
      const createDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: '123'}),
      });

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: getRouterConfig({
          detectorType: 'metric_issue',
          draft: JSON.stringify({
            highThreshold: '75',
            name: 'Other project',
            projectId: '999999',
          }),
        }),
      });

      await userEvent.click(await screen.findByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(createDetector).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({projectId: project.id}),
          })
        );
      });
    }, 10000);
  });

  describe('Mobile Build Detector URL draft', () => {
    it('restores a mobile build draft from the URL', async () => {
      render(<DetectorNewSettings />, {
        organization: OrganizationFixture({
          ...organization,
          features: [...organization.features, 'preprod-size-monitors-frontend'],
        }),
        initialRouterConfig: {
          ...initialRouterConfig,
          location: {
            ...initialRouterConfig.location,
            query: {
              detectorType: 'preprod_size_analysis',
              draft: JSON.stringify({
                measurement: 'download_size',
                name: 'Shared app size',
              }),
            },
          },
        },
      });

      expect(
        await screen.findByRole('heading', {name: 'Shared app size'})
      ).toBeInTheDocument();
      expect(screen.getByRole('radio', {name: 'Download Size'})).toBeChecked();
    });
  });

  describe('Metric Detector with Metrics dataset', () => {
    it('shows metrics dataset option', async () => {
      const metricsOrganization = OrganizationFixture({
        features: ['visibility-explore-view', 'tracemetrics-enabled'],
      });

      render(<DetectorNewSettings />, {
        organization: metricsOrganization,
        initialRouterConfig: {
          ...initialRouterConfig,
          location: {
            ...initialRouterConfig.location,
            query: {detectorType: 'metric_issue', project: project.id},
          },
        },
      });

      await screen.findByText('New Monitor');

      // Open dataset dropdown
      await userEvent.click(screen.getByText('Errors'));

      expect(screen.getByRole('option', {name: /Metrics/})).toBeInTheDocument();
    });

    it('auto-generates names using application metrics wording', () => {
      expect(
        getDatasetConfig(DetectorDataset.METRICS).formatAggregateForTitle?.('count()')
      ).toBe('Number of application metrics');
    });

    it('can submit a new metric detector with metrics dataset from URL params', async () => {
      const metricsOrganization = OrganizationFixture({
        features: ['visibility-explore-view', 'tracemetrics-enabled'],
      });

      MockApiClient.addMockResponse({
        url: `/organizations/${metricsOrganization.slug}/events/`,
        body: {data: []},
      });

      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${metricsOrganization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: '999'}),
      });

      const {router} = render(<DetectorNewSettings />, {
        organization: metricsOrganization,
        initialRouterConfig: {
          ...initialRouterConfig,
          location: {
            ...initialRouterConfig.location,
            query: {
              detectorType: 'metric_issue',
              project: project.id,
              dataset: 'metrics',
            },
          },
        },
      });

      const title = await screen.findByText('New Monitor');
      await userEvent.click(title);
      await userEvent.keyboard('Metrics Alert{enter}');

      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'High threshold'}),
        '500'
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          `/organizations/${metricsOrganization.slug}/projects/${project.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({
              name: 'Metrics Alert',
              type: 'metric_issue',
              dataSources: [
                expect.objectContaining({
                  dataset: 'events_analytics_platform',
                  eventTypes: ['trace_item_metric'],
                  queryType: 1,
                }),
              ],
            }),
          })
        );
      });

      await waitFor(() => {
        expect(router.location.pathname).toBe(
          `/organizations/${metricsOrganization.slug}/monitors/999/`
        );
      });
    });

    it('prefills the web vital metric when selecting the LCP template', async () => {
      const metricsOrganization = OrganizationFixture({
        features: [
          'visibility-explore-view',
          'tracemetrics-enabled',
          'dashboards-web-vitals-trace-metrics',
        ],
      });

      MockApiClient.addMockResponse({
        url: `/organizations/${metricsOrganization.slug}/events/`,
        body: {data: []},
      });

      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${metricsOrganization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: '999'}),
      });

      render(<DetectorNewSettings />, {
        organization: metricsOrganization,
        initialRouterConfig: {
          ...initialRouterConfig,
          location: {
            ...initialRouterConfig.location,
            query: {detectorType: 'metric_issue', project: project.id},
          },
        },
      });

      await screen.findByText('New Monitor');

      await userEvent.click(screen.getByTestId('template-selector'));
      await userEvent.click(
        await screen.findByRole('option', {name: 'Largest Contentful Paint'})
      );

      expect(screen.getByTestId('template-selector')).toHaveTextContent(
        'Largest Contentful Paint'
      );

      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'High threshold'}),
        '2500'
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          `/organizations/${metricsOrganization.slug}/projects/${project.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({
              dataSources: [
                expect.objectContaining({
                  aggregate: 'p95(value,browser.web_vital.lcp,distribution,millisecond)',
                  dataset: 'events_analytics_platform',
                  eventTypes: ['trace_item_metric'],
                }),
              ],
            }),
          })
        );
      });
    });

    it('can submit a metric detector on a web vital score metric', async () => {
      const metricsOrganization = OrganizationFixture({
        features: [
          'visibility-explore-view',
          'tracemetrics-enabled',
          'dashboards-web-vitals-trace-metrics',
        ],
      });

      MockApiClient.addMockResponse({
        url: `/organizations/${metricsOrganization.slug}/events/`,
        body: {
          data: [
            {
              'metric.name': 'browser.web_vital.lcp',
              'metric.type': 'distribution',
              'metric.unit': 'millisecond',
            },
          ],
        },
      });

      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${metricsOrganization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: MetricDetectorFixture({id: '999'}),
      });

      render(<DetectorNewSettings />, {
        organization: metricsOrganization,
        initialRouterConfig: {
          ...initialRouterConfig,
          location: {
            ...initialRouterConfig.location,
            query: {
              detectorType: 'metric_issue',
              project: project.id,
              dataset: 'metrics',
            },
          },
        },
      });

      await userEvent.click(
        await screen.findByRole('button', {name: 'browser.web_vital.lcp'})
      );
      await userEvent.click(
        await screen.findByRole('option', {name: /browser\.web_vital\.lcp\.score/})
      );

      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'High threshold'}),
        '0.5'
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalledWith(
          `/organizations/${metricsOrganization.slug}/projects/${project.id}/detectors/`,
          expect.objectContaining({
            data: expect.objectContaining({
              dataSources: [
                expect.objectContaining({
                  aggregate: expect.stringContaining(
                    '(tags[score.ratio.lcp,percentage],browser.web_vital.lcp,distribution,millisecond)'
                  ),
                  eventTypes: ['trace_item_metric'],
                }),
              ],
            }),
          })
        );
      });
    });
  });

  describe('Uptime Detector', () => {
    // Pasting re-renders the form once instead of once per character.
    async function pasteInto(
      textbox: HTMLElement,
      text: string,
      user: Pick<typeof userEvent, 'click' | 'paste'> = userEvent
    ) {
      await user.click(textbox);
      await user.paste(text);
    }

    const uptimeRouterConfig = {
      ...initialRouterConfig,
      location: {
        ...initialRouterConfig.location,
        query: {detectorType: 'uptime_domain_failure', project: project.id},
      },
    };

    it('shows detect and resolve fields and submits default thresholds', async () => {
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: UptimeDetectorFixture(),
      });

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: uptimeRouterConfig,
      });

      const title = await screen.findByText('New Monitor');
      await userEvent.click(title);
      await userEvent.keyboard('Uptime Monitor{enter}');

      await pasteInto(
        screen.getByRole('textbox', {name: 'description'}),
        'This is my uptime monitor description'
      );

      await pasteInto(
        screen.getByRole('textbox', {name: 'URL'}),
        'https://uptime.example.com'
      );

      // Change method to POST
      await selectEvent.select(screen.getByRole('combobox', {name: 'Method'}), 'POST');

      // Add headers
      await pasteInto(
        screen.getByRole('textbox', {name: 'Name of header 1'}),
        'X-API-Key'
      );
      await pasteInto(
        screen.getByRole('textbox', {name: 'Value of X-API-Key'}),
        'secret-key-123'
      );

      // Add body
      const bodyInput = screen.getByRole('textbox', {name: 'Body'});
      await userEvent.click(bodyInput);
      await userEvent.paste('{"test": "data"}');

      // Issue preview reflects the URL
      expect(
        screen.getByText('Downtime detected for uptime.example.com')
      ).toBeInTheDocument();

      await selectEvent.openMenu(screen.getByLabelText('Select Environment'));
      expect(
        screen.queryByRole('menuitemradio', {name: 'All Environments'})
      ).not.toBeInTheDocument();
      await selectEvent.select(screen.getByLabelText('Select Environment'), 'production');

      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalled();
      });

      expect(mockCreateDetector).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        expect.objectContaining({
          data: expect.objectContaining({
            config: {
              downtimeThreshold: 3,
              environment: 'production',
              mode: 1,
              recoveryThreshold: 1,
            },
            dataSources: [
              {
                assertion: {
                  root: {
                    id: expect.any(String),
                    op: 'and',
                    children: [
                      {
                        id: expect.any(String),
                        op: 'status_code_check',
                        operator: {cmp: 'greater_than'},
                        value: 199,
                      },
                      {
                        id: expect.any(String),
                        op: 'status_code_check',
                        operator: {cmp: 'less_than'},
                        value: 300,
                      },
                    ],
                  },
                },
                intervalSeconds: 60,
                method: 'POST',
                timeoutMs: 5000,
                traceSampling: undefined,
                url: 'https://uptime.example.com',
                headers: [['X-API-Key', 'secret-key-123']],
                body: '{"test": "data"}',
              },
            ],
            name: 'Uptime Monitor',
            description: 'This is my uptime monitor description',
            projectId: '2',
            type: 'uptime_domain_failure',
          }),
        })
      );
    });

    it('prefills the first environment when the URL has several', async () => {
      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: {
          ...uptimeRouterConfig,
          location: {
            ...uptimeRouterConfig.location,
            query: {
              ...uptimeRouterConfig.location.query,
              environment: ['production', 'staging'],
            },
          },
        },
      });

      expect(await screen.findByLabelText('Select Environment')).toBeInTheDocument();
      expect(screen.getByText('production')).toBeInTheDocument();
      expect(screen.queryByText('staging')).not.toBeInTheDocument();
    });

    async function fillUptimeRequest(user: ReturnType<typeof userEvent.setup>) {
      await pasteInto(
        screen.getByRole('textbox', {name: 'URL'}),
        'https://uptime.example.com',
        user
      );
      await selectEvent.select(screen.getByRole('combobox', {name: 'Method'}), 'POST', {
        user,
      });
      await pasteInto(
        screen.getByRole('textbox', {name: 'Name of header 1'}),
        'Authorization',
        user
      );
      await pasteInto(
        screen.getByRole('textbox', {name: 'Value of Authorization'}),
        'Bearer secret',
        user
      );
      await pasteInto(
        screen.getByRole('textbox', {name: 'Body'}),
        '{"token": "secret"}',
        user
      );
    }

    function getDraftValues(router: {location: {query: Record<string, unknown>}}) {
      const draft = router.location.query.draft;
      return typeof draft === 'string' ? JSON.parse(draft) : undefined;
    }

    describe('with fake timers', () => {
      afterEach(() => {
        try {
          cleanup();
          act(() => jest.runOnlyPendingTimers());
        } finally {
          jest.useRealTimers();
        }
      });

      it('leaves headers and body out of the URL draft', async () => {
        const {router} = render(<DetectorNewSettings />, {
          organization,
          initialRouterConfig: uptimeRouterConfig,
        });

        await screen.findByRole('textbox', {name: 'URL'});
        jest.useFakeTimers();
        const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
        await fillUptimeRequest(user);
        // A last edit, so the asserted draft is written after the headers and body.
        await user.click(screen.getByRole('checkbox', {name: 'Allow Sampling'}));

        await waitFor(() => {
          expect(getDraftValues(router)?.traceSampling).toBe(true);
        });
        const values = getDraftValues(router);
        expect(values).toEqual(
          expect.objectContaining({method: 'POST', url: 'https://uptime.example.com'})
        );
        expect(JSON.stringify(values)).not.toContain('secret');
      });
    });

    it('does not restore headers or a URL with credentials from a link', async () => {
      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: {
          ...uptimeRouterConfig,
          location: {
            ...uptimeRouterConfig.location,
            query: {
              ...uptimeRouterConfig.location.query,
              draft: JSON.stringify({
                headers: [['Authorization', 'Bearer secret']],
                name: 'Shared uptime',
                url: 'https://user:secret@shared.example.com',
              }),
            },
          },
        },
      });

      expect(
        await screen.findByRole('heading', {name: 'Shared uptime'})
      ).toBeInTheDocument();
      expect(screen.getByRole('textbox', {name: 'URL'})).toHaveValue('');
      expect(screen.getByRole('textbox', {name: 'Name of header 1'})).toHaveValue('');
    });

    it('restores an uptime draft from the URL', async () => {
      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: {
          ...uptimeRouterConfig,
          location: {
            ...uptimeRouterConfig.location,
            query: {
              ...uptimeRouterConfig.location.query,
              draft: JSON.stringify({
                method: 'POST',
                name: 'Shared uptime',
                url: 'https://shared.example.com',
              }),
            },
          },
        },
      });

      expect(await screen.findByRole('textbox', {name: 'URL'})).toHaveValue(
        'https://shared.example.com'
      );
      expect(screen.getByRole('heading', {name: 'Shared uptime'})).toBeInTheDocument();
    });

    it('submits custom thresholds when changed', async () => {
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: UptimeDetectorFixture(),
      });

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: uptimeRouterConfig,
      });

      await pasteInto(
        screen.getByRole('textbox', {name: 'URL'}),
        'https://uptime-custom.example.com'
      );

      await selectEvent.select(screen.getByLabelText('Select Environment'), 'production');

      await userEvent.clear(screen.getByRole('spinbutton', {name: 'Failure Threshold'}));
      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'Failure Threshold'}),
        '5'
      );

      await userEvent.clear(screen.getByRole('spinbutton', {name: 'Recovery Threshold'}));
      await userEvent.type(
        screen.getByRole('spinbutton', {name: 'Recovery Threshold'}),
        '4'
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalled();
      });

      expect(mockCreateDetector).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        expect.objectContaining({
          data: expect.objectContaining({
            config: {
              downtimeThreshold: '5',
              environment: 'production',
              mode: 1,
              recoveryThreshold: '4',
            },
            dataSources: [
              {
                assertion: {
                  root: {
                    id: expect.any(String),
                    op: 'and',
                    children: [
                      {
                        id: expect.any(String),
                        op: 'status_code_check',
                        operator: {cmp: 'greater_than'},
                        value: 199,
                      },
                      {
                        id: expect.any(String),
                        op: 'status_code_check',
                        operator: {cmp: 'less_than'},
                        value: 300,
                      },
                    ],
                  },
                },
                intervalSeconds: 60,
                method: 'GET',
                timeoutMs: 5000,
                traceSampling: undefined,
                url: 'https://uptime-custom.example.com',
                headers: [],
                body: null,
              },
            ],
            name: 'Uptime check for uptime-custom.example.com',
            projectId: '2',
            type: 'uptime_domain_failure',
          }),
        })
      );
    });
  });

  describe('Cron Detector', () => {
    function getSpinbuttonByName(name: string) {
      return screen
        .getAllByRole('spinbutton')
        .find(element => element.getAttribute('name') === name)!;
    }

    const cronRouterConfig = {
      ...initialRouterConfig,
      location: {
        ...initialRouterConfig.location,
        query: {detectorType: 'monitor_check_in_failure', project: project.id},
      },
    };

    it('submits default cron config with no changes', async () => {
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: CronDetectorFixture({id: '999'}),
      });

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: cronRouterConfig,
      });

      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalled();
      });

      expect(mockCreateDetector).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        expect.objectContaining({
          data: expect.objectContaining({
            type: 'monitor_check_in_failure',
            name: 'New Monitor',
            projectId: project.id,
            workflowIds: [],
            dataSources: expect.arrayContaining([
              expect.objectContaining({
                name: 'New Monitor',
                config: expect.objectContaining({
                  schedule: '0 0 * * *',
                  schedule_type: 'crontab',
                  timezone: 'UTC',
                  checkin_margin: 1,
                  failure_issue_threshold: 1,
                  max_runtime: 30,
                  recovery_threshold: 1,
                }),
              }),
            ]),
          }),
        })
      );
    });

    describe('with fake timers', () => {
      afterEach(() => {
        try {
          cleanup();
          act(() => jest.runOnlyPendingTimers());
        } finally {
          jest.useRealTimers();
        }
      });

      it('restores an edited cron draft when the URL is reopened', async () => {
        const {router, unmount} = render(<DetectorNewSettings />, {
          organization,
          initialRouterConfig: cronRouterConfig,
        });
        await screen.findByText('Set margins');
        expect(screen.getByText('Select Instrumentation Method')).toBeInTheDocument();
        const gracePeriod = getSpinbuttonByName('checkinMargin');
        jest.useFakeTimers();
        const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
        await user.clear(gracePeriod);
        await user.type(gracePeriod, '7');
        await waitFor(() => {
          expect(router.location.query.draft).toContain('"checkinMargin":7');
        });
        const sharedQuery = {...router.location.query} as Record<string, string>;
        unmount();

        render(<DetectorNewSettings />, {
          organization,
          initialRouterConfig: {
            ...cronRouterConfig,
            location: {...cronRouterConfig.location, query: sharedQuery},
          },
        });

        await act(() => jest.advanceTimersByTimeAsync(0));
        expect(getSpinbuttonByName('checkinMargin')).toHaveValue(7);
        expect(screen.getByTestId('form-sections')).toBeVisible();
      });
    });

    it('shows the guide when a draft link also has auto-instrumentation guide params', async () => {
      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: {
          ...cronRouterConfig,
          location: {
            ...cronRouterConfig.location,
            query: {
              ...cronRouterConfig.location.query,
              platform: 'php',
              guide: 'upsert',
              draft: JSON.stringify({checkinMargin: ''}),
            },
          },
        },
      });

      expect(
        await screen.findByText('Select Instrumentation Method')
      ).toBeInTheDocument();
      expect(screen.getByTestId('form-sections')).not.toBeVisible();
      expect(screen.getByRole('button', {name: 'Create Monitor'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });

    it('does not open a guide for the restored project when given a draft link', async () => {
      const phpProject = ProjectFixture({id: '3', slug: 'php-project', platform: 'php'});
      ProjectsStore.loadInitialData([project, phpProject]);

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: {
          ...cronRouterConfig,
          location: {
            ...cronRouterConfig.location,
            query: {
              detectorType: 'monitor_check_in_failure',
              draft: JSON.stringify({checkinMargin: '', projectId: phpProject.id}),
            },
          },
        },
      });

      expect(
        await screen.findByText('Select Instrumentation Method')
      ).toBeInTheDocument();
      expect(screen.getByTestId('form-sections')).toBeVisible();
      expect(getSpinbuttonByName('checkinMargin')).toHaveValue(null);
    });

    it('submits crons config with changes', async () => {
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: CronDetectorFixture({id: '999'}),
      });

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: cronRouterConfig,
      });

      const description = screen.getByRole('textbox', {name: 'description'});
      await userEvent.click(description);
      await userEvent.paste('This is my cron monitor description');

      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalled();
      });

      expect(mockCreateDetector).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        expect.objectContaining({
          data: expect.objectContaining({
            type: 'monitor_check_in_failure',
            name: 'New Monitor',
            description: 'This is my cron monitor description',
          }),
        })
      );
    });

    it('submits a typed interval schedule value as a number', async () => {
      const mockCreateDetector = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        body: CronDetectorFixture({id: '999'}),
      });

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: cronRouterConfig,
      });

      await selectEvent.select(
        await screen.findByRole('combobox', {name: /^Schedule/}),
        'Interval'
      );

      const intervalValue = screen.getByRole('spinbutton', {name: 'Interval Frequency'});
      await userEvent.clear(intervalValue);
      await userEvent.type(intervalValue, '5');

      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      await waitFor(() => {
        expect(mockCreateDetector).toHaveBeenCalled();
      });

      expect(mockCreateDetector).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        expect.objectContaining({
          data: expect.objectContaining({
            dataSources: [
              expect.objectContaining({
                config: expect.objectContaining({
                  schedule: [5, 'day'],
                  schedule_type: 'interval',
                }),
              }),
            ],
          }),
        })
      );
    });

    it('displays slug errors on the name field and in a toast', async () => {
      const errorMessage = 'The slug "new-test-cron-job" is already in use.';
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        statusCode: 400,
        body: {dataSources: {slug: [errorMessage]}},
      });

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: cronRouterConfig,
      });

      const title = await screen.findByText('New Monitor');
      await userEvent.click(title);
      await userEvent.keyboard('new-test-cron-job{enter}');

      await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

      // The slug error is mapped to the name field and also shown in a toast.
      expect(await screen.findAllByText(errorMessage)).toHaveLength(2);
      expect(
        within(screen.getByRole('region', {name: /Notifications/})).getByText(
          errorMessage
        )
      ).toBeInTheDocument();
      expect(screen.queryByText('Unable to create monitor')).not.toBeInTheDocument();
    });

    it('displays schedule config errors on the schedule field and in a toast', async () => {
      const errorMessage = 'Invalid schedule for schedule unit count';
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        method: 'POST',
        statusCode: 400,
        body: {dataSources: {config: {schedule: [errorMessage]}}},
      });

      render(<DetectorNewSettings />, {
        organization,
        initialRouterConfig: cronRouterConfig,
      });

      await userEvent.click(await screen.findByRole('button', {name: 'Create Monitor'}));

      expect(await screen.findAllByText(errorMessage)).toHaveLength(2);
      expect(
        within(screen.getByRole('region', {name: /Notifications/})).getByText(
          errorMessage
        )
      ).toBeInTheDocument();
    });
  });
});
