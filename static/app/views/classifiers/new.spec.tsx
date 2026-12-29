import {ConversationFixture} from 'sentry-fixture/conversation';
import {MetricDetectorFixture} from 'sentry-fixture/detectors';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';
import {PrebuiltClassifierFixture} from 'sentry-fixture/prebuiltClassifier';
import {ProjectFixture} from 'sentry-fixture/project';
import {TelemetryClassifierFixture} from 'sentry-fixture/telemetryClassifier';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {ProjectsStore} from 'sentry/stores/projectsStore';

import NewClassifier from './new';

const PREBUILT_CLASSIFIERS = [
  PrebuiltClassifierFixture(),
  PrebuiltClassifierFixture({
    key: 'tool_failure',
    name: 'Tool failure',
    description: 'When a tool fails.',
    resultAttribute: 'tool_failure',
  }),
];

describe('NewClassifier', () => {
  const organization = OrganizationFixture({
    access: ['alerts:write', 'org:read', 'project:read'],
    features: ['classifiers-ui'],
  });
  const path = `/organizations/${organization.slug}/seer/classifiers/new/`;
  const frontend = ProjectFixture({id: '1', slug: 'frontend', isMember: true});
  const backend = ProjectFixture({
    id: '2',
    slug: 'backend',
    isMember: true,
    environments: ['production'],
  });

  function renderPage(query: Record<string, string | string[]> = {}) {
    return render(<NewClassifier />, {
      organization,
      initialRouterConfig: {
        location: {pathname: path, query},
        route: '/organizations/:orgId/seer/classifiers/new/',
      },
    });
  }

  beforeEach(() => {
    localStorage.clear();
    MockApiClient.clearMockResponses();
    ProjectsStore.loadInitialData([frontend, backend]);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/projects/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/classifiers/prebuilt/`,
      body: PREBUILT_CLASSIFIERS,
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      body: [OrganizationIntegrationsFixture()],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: [], meta: {fields: {}, units: {}}},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/recent-searches/`,
      body: [],
    });
  });

  it('keeps the project from the page filters', async () => {
    renderPage({project: '2'});

    expect(
      await screen.findByRole('button', {name: 'Project backend'})
    ).toBeInTheDocument();
  });

  it('narrows a multi-project selection to one project', async () => {
    renderPage({project: ['2', '1']});

    expect(
      await screen.findByRole('button', {name: 'Project backend'})
    ).toBeInTheDocument();
  });

  it('preselects a project sending agent data when none is selected', async () => {
    ProjectsStore.loadInitialData([
      frontend,
      {...backend, hasInsightsAgentMonitoring: true},
    ]);

    renderPage();

    expect(
      await screen.findByRole('button', {name: 'Project backend'})
    ).toBeInTheDocument();
  });

  it('only lets one project be selected and offers no way to clear it', async () => {
    renderPage({project: '1'});

    await userEvent.click(await screen.findByRole('button', {name: 'Project frontend'}));
    await userEvent.click(await screen.findByRole('option', {name: 'backend'}));

    expect(
      await screen.findByRole('button', {name: 'Project backend'})
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: /clear/i})).not.toBeInTheDocument();
  });

  it('requires a prebuilt classifier before moving to the next step', async () => {
    renderPage({project: '1'});

    expect(await screen.findByRole('button', {name: 'Next'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );

    await userEvent.click(await screen.findByRole('radio', {name: /User frustration/}));

    expect(screen.getByRole('radio', {name: /User frustration/})).toBeChecked();
    expect(screen.getByRole('button', {name: 'Next'})).not.toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });

  it('stores the selected prebuilt classifier in the URL', async () => {
    const {router} = renderPage({project: '1'});

    await userEvent.click(await screen.findByRole('radio', {name: /Tool failure/}));

    await waitFor(() => {
      expect(router.location.query.prebuilt).toBe('tool_failure');
    });
  });

  it('restores the prebuilt classifier from the URL', async () => {
    renderPage({project: '1', prebuilt: 'tool_failure'});

    expect(await screen.findByRole('radio', {name: /Tool failure/})).toBeChecked();

    await userEvent.click(screen.getByRole('button', {name: 'Next'}));

    expect(await screen.findByRole('textbox', {name: /Classifier title/})).toHaveValue(
      'Tool failure'
    );
    expect(screen.getByRole('textbox', {name: /Attribute name/})).toHaveValue(
      'tool_failure'
    );
  });

  it('ignores an unknown prebuilt classifier in the URL', async () => {
    renderPage({project: '1', prebuilt: 'unknown'});

    expect(await screen.findByRole('radio', {name: /Tool failure/})).not.toBeChecked();
    expect(screen.getByRole('button', {name: 'Next'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });

  it('creates the classifier and opens its detail page', async () => {
    const createMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/classifiers/`,
      method: 'POST',
      body: TelemetryClassifierFixture({id: '42'}),
    });

    const {router} = renderPage({
      project: '2',
      environment: 'production',
      agent: 'support',
      query: 'conversation.errors:>0',
    });

    await userEvent.click(await screen.findByRole('radio', {name: /User frustration/}));
    await userEvent.click(screen.getByRole('button', {name: 'Next'}));

    const title = await screen.findByRole('textbox', {name: /Classifier title/});
    expect(title).toHaveValue('User frustration');
    expect(screen.getByRole('textbox', {name: /Attribute name/})).toHaveValue(
      'user_frustration'
    );

    await userEvent.clear(title);
    await userEvent.type(title, 'Frustrated users');
    await userEvent.click(screen.getByRole('button', {name: 'Create classifier'}));

    await waitFor(() => {
      expect(createMock).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          method: 'POST',
          data: {
            dataset: 'conversation',
            filterQuery:
              '(environment:["production"] (gen_ai.agent.name:["support"] OR gen_ai.function_id:["support"])) and (conversation.errors:>0)',
            name: 'Frustrated users',
            prebuiltClassifierKey: 'user_frustration',
            project: 2,
            resultAttribute: 'user_frustration',
          },
        })
      );
    });
    await waitFor(() => {
      expect(router.location.pathname).toBe(
        `/organizations/${organization.slug}/seer/classifiers/42/`
      );
    });
  });

  it('creates a monitor and an alert that only notifies the chosen channel', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/classifiers/`,
      method: 'POST',
      body: TelemetryClassifierFixture({
        id: '42',
        binaryThreshold: 0.8,
        outputType: 'binary',
        name: 'Tool failure',
        projectId: '1',
        resultAttribute: 'tool_failure',
      }),
    });
    const monitorMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/projects/1/detectors/`,
      method: 'POST',
      body: MetricDetectorFixture({id: '7'}),
    });
    const alertMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      method: 'POST',
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/15/channels/`,
      body: {results: [{id: 'C1', name: 'alerts', display: '#alerts', type: 'public'}]},
    });

    renderPage({project: '1', prebuilt: 'tool_failure'});

    await userEvent.click(await screen.findByRole('button', {name: 'Next'}));
    await userEvent.click(await screen.findByRole('radio', {name: 'Custom threshold'}));
    const threshold = screen.getByRole('spinbutton', {name: 'Alert threshold'});
    await userEvent.clear(threshold);
    await userEvent.type(threshold, '25');
    expect(screen.getByRole('button', {name: 'Create classifier'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    await userEvent.click(screen.getByRole('checkbox', {name: /Integration/}));
    await selectEvent.select(screen.getByRole('combobox', {name: 'channel'}), '#alerts');
    await userEvent.click(screen.getByRole('button', {name: 'Create classifier'}));

    await waitFor(() => expect(alertMock).toHaveBeenCalled());
    expect(monitorMock.mock.calls[0][1].data).toMatchObject({
      name: 'Tool failure: too many matches',
      conditionGroup: {conditions: [{comparison: 25}, {comparison: 25}]},
      config: {classifierId: 42},
    });
    expect(alertMock.mock.calls[0][1].data).toMatchObject({
      detectorIds: ['7'],
      actionFilters: [{actions: [{type: 'slack', integrationId: '15'}]}],
    });
  });

  it('shows the enrichment prefix next to the attribute name', async () => {
    renderPage({project: '1', prebuilt: 'tool_failure'});

    await userEvent.click(await screen.findByRole('button', {name: 'Next'}));
    await userEvent.click(await screen.findByText('sentry.enrichment.'));

    expect(screen.getByRole('textbox', {name: /Attribute name/})).toHaveFocus();
  });

  it('rejects attribute names with invalid characters', async () => {
    const createMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/classifiers/`,
      method: 'POST',
      body: TelemetryClassifierFixture({id: '42'}),
    });

    renderPage({project: '1', prebuilt: 'tool_failure'});

    await userEvent.click(await screen.findByRole('button', {name: 'Next'}));

    const attribute = await screen.findByRole('textbox', {name: /Attribute name/});
    await userEvent.clear(attribute);
    await userEvent.type(attribute, 'Tool Failure');
    await userEvent.click(screen.getByRole('button', {name: 'Create classifier'}));

    await waitFor(() => {
      expect(attribute).toHaveAttribute('aria-invalid', 'true');
    });
    expect(createMock).not.toHaveBeenCalled();
  });

  it('keeps edits when going back and shows server errors on the field', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/classifiers/`,
      method: 'POST',
      statusCode: 400,
      body: {
        resultAttribute: ['Another classifier in this project uses this attribute.'],
      },
    });

    renderPage({project: '1'});

    await userEvent.click(await screen.findByRole('radio', {name: /Tool failure/}));
    await userEvent.click(screen.getByRole('button', {name: 'Next'}));

    const title = await screen.findByRole('textbox', {name: /Classifier title/});
    await userEvent.type(title, ' v2');
    await userEvent.click(screen.getByRole('button', {name: 'Back'}));
    await userEvent.click(await screen.findByRole('button', {name: 'Next'}));

    expect(await screen.findByRole('textbox', {name: /Classifier title/})).toHaveValue(
      'Tool failure v2'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Create classifier'}));

    await waitFor(() => {
      expect(screen.getByRole('textbox', {name: /Attribute name/})).toHaveAttribute(
        'aria-invalid',
        'true'
      );
    });
  });

  describe('with previews', () => {
    const previewOrganization = OrganizationFixture({
      access: ['alerts:write', 'org:read', 'project:read'],
      features: ['classifiers-ui', 'classifiers-custom'],
    });
    const previewUrl = `/organizations/${organization.slug}/classifiers/preview/`;
    const compileUrl = `/organizations/${organization.slug}/classifiers/compile/`;
    const compiled = {
      compileId: 'compile-1',
      outputType: 'binary',
      name: 'Refund requested',
      resultAttribute: 'refund_requested',
    };

    function renderPreviewPage(query: Record<string, string> = {}) {
      return render(<NewClassifier />, {
        organization: previewOrganization,
        initialRouterConfig: {
          location: {pathname: path, query: {project: '1', ...query}},
          route: '/organizations/:orgId/seer/classifiers/new/',
        },
      });
    }

    function mockPreview() {
      return MockApiClient.addMockResponse({
        url: previewUrl,
        method: 'POST',
        body: {matches: [ConversationFixture({title: 'Where is my refund?'})], total: 25},
      });
    }

    it('shows the conversations that a prebuilt classifier matches', async () => {
      const previewMock = mockPreview();
      renderPreviewPage({query: 'conversation.errors:>0'});

      expect(await screen.findByRole('button', {name: 'Preview'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );

      await userEvent.click(await screen.findByRole('radio', {name: /Tool failure/}));
      await userEvent.click(screen.getByRole('button', {name: 'Preview'}));

      expect(await screen.findByText('Where is my refund?')).toBeInTheDocument();
      expect(
        screen.getByRole('heading', {name: 'Matched Conversations'})
      ).toBeInTheDocument();
      expect(screen.getByText('1/25')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Re-run Preview'})).toBeEnabled();
      expect(previewMock).toHaveBeenCalledWith(
        previewUrl,
        expect.objectContaining({
          data: {
            dataset: 'conversation',
            filterQuery: 'conversation.errors:>0',
            prebuiltClassifierKey: 'tool_failure',
            project: 1,
          },
        })
      );
    });

    it('keeps the results when coming back from the next step', async () => {
      mockPreview();
      renderPreviewPage({prebuilt: 'tool_failure'});

      await screen.findByRole('radio', {name: /Tool failure/});
      await userEvent.click(screen.getByRole('button', {name: 'Preview'}));
      await screen.findByText('Where is my refund?');
      await userEvent.click(screen.getByRole('button', {name: 'Next'}));
      await userEvent.click(await screen.findByRole('button', {name: 'Back'}));

      expect(await screen.findByText('Where is my refund?')).toBeInTheDocument();
    });

    it('clears the results when another classifier is selected', async () => {
      mockPreview();
      renderPreviewPage({prebuilt: 'tool_failure'});

      await screen.findByRole('radio', {name: /Tool failure/});
      await userEvent.click(screen.getByRole('button', {name: 'Preview'}));
      await screen.findByText('Where is my refund?');
      await userEvent.click(screen.getByRole('radio', {name: /User frustration/}));

      expect(screen.queryByText('Where is my refund?')).not.toBeInTheDocument();
      expect(
        screen.queryByRole('heading', {name: 'Matched Conversations'})
      ).not.toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Preview'}));
      await screen.findByText('Where is my refund?');
      await userEvent.click(screen.getByRole('radio', {name: /Custom classifier/}));

      expect(screen.queryByText('Where is my refund?')).not.toBeInTheDocument();
    });

    it('compiles a custom prompt once to preview it and continue', async () => {
      const compileMock = MockApiClient.addMockResponse({
        url: compileUrl,
        method: 'POST',
        body: compiled,
      });
      const previewMock = mockPreview();
      renderPreviewPage();

      await userEvent.click(
        await screen.findByRole('radio', {name: /Custom classifier/})
      );
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Custom prompt'}),
        'refunds'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Preview'}));

      expect(await screen.findByText('Where is my refund?')).toBeInTheDocument();
      expect(previewMock).toHaveBeenCalledWith(
        previewUrl,
        expect.objectContaining({
          data: {
            compileId: 'compile-1',
            dataset: 'conversation',
            filterQuery: '',
            project: 1,
          },
        })
      );

      await userEvent.click(screen.getByRole('button', {name: 'Next'}));

      expect(await screen.findByRole('textbox', {name: /Classifier title/})).toHaveValue(
        'Refund requested'
      );
      expect(compileMock).toHaveBeenCalledTimes(1);
    });

    it('explains a rejected custom prompt instead of previewing it', async () => {
      MockApiClient.addMockResponse({
        url: compileUrl,
        method: 'POST',
        statusCode: 400,
        body: {
          naturalLanguagePrompt: ['This prompt is too vague.'],
          code: 'too_vague',
          explanation: 'It is not clear what counts as good.',
        },
      });
      const previewMock = mockPreview();
      renderPreviewPage();

      await userEvent.click(
        await screen.findByRole('radio', {name: /Custom classifier/})
      );
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Custom prompt'}),
        'good chats'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Preview'}));

      expect(
        await screen.findByText(
          'This prompt is too vague. It is not clear what counts as good.'
        )
      ).toBeInTheDocument();
      expect(previewMock).not.toHaveBeenCalled();
    });

    it('compiles an expired custom prompt again on the next run', async () => {
      const compileMock = MockApiClient.addMockResponse({
        url: compileUrl,
        method: 'POST',
        body: compiled,
      });
      MockApiClient.addMockResponse({
        url: previewUrl,
        method: 'POST',
        statusCode: 400,
        body: {compileId: ["This compiled prompt doesn't exist or has expired."]},
      });
      renderPreviewPage();

      await userEvent.click(
        await screen.findByRole('radio', {name: /Custom classifier/})
      );
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Custom prompt'}),
        'refunds'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Preview'}));
      await waitFor(() =>
        expect(screen.getByRole('button', {name: 'Re-run Preview'})).toBeEnabled()
      );

      mockPreview();
      await userEvent.click(screen.getByRole('button', {name: 'Re-run Preview'}));

      expect(await screen.findByText('Where is my refund?')).toBeInTheDocument();
      expect(compileMock).toHaveBeenCalledTimes(2);
    });
  });

  describe('with custom classifiers', () => {
    const customOrganization = OrganizationFixture({
      access: ['alerts:write', 'org:read', 'project:read'],
      features: ['classifiers-ui', 'classifiers-custom'],
    });
    const options = {
      organization: customOrganization,
      initialRouterConfig: {
        location: {pathname: path, query: {dataset: 'conversation', project: '1'}},
        route: '/organizations/:orgId/seer/classifiers/new/',
      },
    };
    const compileUrl = `/organizations/${organization.slug}/classifiers/compile/`;
    const compiled = {
      compileId: 'compile-1',
      outputType: 'binary',
      name: 'Refund requested',
      resultAttribute: 'refund_requested',
    };

    it('creates a classifier from a custom prompt', async () => {
      const compileMock = MockApiClient.addMockResponse({
        url: compileUrl,
        method: 'POST',
        body: compiled,
      });
      const createMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/classifiers/`,
        method: 'POST',
        body: TelemetryClassifierFixture({id: '42'}),
      });

      const {router} = render(<NewClassifier />, options);

      await userEvent.click(
        await screen.findByRole('radio', {name: /Custom classifier/})
      );
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Custom prompt'}),
        ' refund requests '
      );
      await userEvent.click(screen.getByRole('button', {name: 'Next'}));

      expect(await screen.findByRole('textbox', {name: /Classifier title/})).toHaveValue(
        'Refund requested'
      );
      expect(screen.getByRole('textbox', {name: /Attribute name/})).toHaveValue(
        'refund_requested'
      );
      expect(compileMock).toHaveBeenCalledWith(
        compileUrl,
        expect.objectContaining({
          data: {
            dataset: 'conversation',
            naturalLanguagePrompt: 'refund requests',
            project: 1,
          },
        })
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create classifier'}));

      await waitFor(() => {
        expect(router.location.pathname).toBe(
          `/organizations/${organization.slug}/seer/classifiers/42/`
        );
      });
      expect(createMock).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: {
            compileId: 'compile-1',
            dataset: 'conversation',
            filterQuery: '',
            name: 'Refund requested',
            project: 1,
            resultAttribute: 'refund_requested',
          },
        })
      );
    });

    it('only compiles again when the custom prompt changes', async () => {
      const compileMock = MockApiClient.addMockResponse({
        url: compileUrl,
        method: 'POST',
        body: compiled,
      });

      render(<NewClassifier />, options);

      await userEvent.click(
        await screen.findByRole('radio', {name: /Custom classifier/})
      );
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Custom prompt'}),
        'refunds'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Next'}));
      await userEvent.type(
        await screen.findByRole('textbox', {name: /Classifier title/}),
        ' v2'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Back'}));
      await userEvent.click(await screen.findByRole('button', {name: 'Next'}));

      expect(await screen.findByRole('textbox', {name: /Classifier title/})).toHaveValue(
        'Refund requested v2'
      );
      expect(compileMock).toHaveBeenCalledTimes(1);

      await userEvent.click(screen.getByRole('button', {name: 'Back'}));
      await userEvent.type(
        await screen.findByRole('textbox', {name: 'Custom prompt'}),
        ' or returns'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Next'}));

      expect(await screen.findByRole('textbox', {name: /Classifier title/})).toHaveValue(
        'Refund requested'
      );
      expect(compileMock).toHaveBeenCalledTimes(2);
    });

    it('restores the suggestions after switching to a prebuilt classifier and back', async () => {
      MockApiClient.addMockResponse({url: compileUrl, method: 'POST', body: compiled});

      render(<NewClassifier />, options);

      await userEvent.click(
        await screen.findByRole('radio', {name: /Custom classifier/})
      );
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Custom prompt'}),
        'refunds'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Next'}));
      await userEvent.click(await screen.findByRole('button', {name: 'Back'}));
      await userEvent.click(await screen.findByRole('radio', {name: /Tool failure/}));
      expect(screen.getByRole('radio', {name: /Custom classifier/})).not.toBeChecked();

      await userEvent.click(screen.getByRole('button', {name: 'Next'}));
      expect(await screen.findByRole('textbox', {name: /Classifier title/})).toHaveValue(
        'Tool failure'
      );

      await userEvent.click(screen.getByRole('button', {name: 'Back'}));
      await userEvent.click(
        await screen.findByRole('radio', {name: /Custom classifier/})
      );
      await userEvent.click(screen.getByRole('button', {name: 'Next'}));
      expect(await screen.findByRole('textbox', {name: /Classifier title/})).toHaveValue(
        'Refund requested'
      );
    });

    it('explains a rejected custom prompt until it is changed', async () => {
      MockApiClient.addMockResponse({
        url: compileUrl,
        method: 'POST',
        statusCode: 400,
        body: {
          naturalLanguagePrompt: ['This prompt is too vague.'],
          code: 'too_vague',
          explanation: 'It is not clear what counts as good.',
        },
      });

      render(<NewClassifier />, options);

      await userEvent.click(
        await screen.findByRole('radio', {name: /Custom classifier/})
      );
      const prompt = screen.getByRole('textbox', {name: 'Custom prompt'});
      await userEvent.type(prompt, 'good chats');
      await userEvent.click(screen.getByRole('button', {name: 'Next'}));

      expect(
        await screen.findByText(
          'This prompt is too vague. It is not clear what counts as good.'
        )
      ).toBeInTheDocument();
      expect(prompt).toBeInvalid();

      await userEvent.type(prompt, ' about refunds');
      await waitFor(() => {
        expect(screen.queryByText(/This prompt is too vague/)).not.toBeInTheDocument();
      });
      expect(prompt).toBeValid();
    });

    it('can retry the same custom prompt after a failure', async () => {
      MockApiClient.addMockResponse({
        url: compileUrl,
        method: 'POST',
        statusCode: 503,
        body: {detail: 'Service temporarily unavailable. Please try again.'},
      });

      render(<NewClassifier />, options);

      await userEvent.click(
        await screen.findByRole('radio', {name: /Custom classifier/})
      );
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Custom prompt'}),
        'refunds'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Next'}));
      expect(
        await screen.findByText('Service temporarily unavailable. Please try again.')
      ).toBeInTheDocument();

      MockApiClient.addMockResponse({url: compileUrl, method: 'POST', body: compiled});
      await userEvent.click(screen.getByRole('button', {name: 'Next'}));

      expect(
        await screen.findByRole('textbox', {name: /Classifier title/})
      ).toBeInTheDocument();
    });

    it('offers a custom classifier when prebuilt classifiers fail to load', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/classifiers/prebuilt/`,
        statusCode: 500,
        body: {},
      });

      render(<NewClassifier />, options);

      expect(
        await screen.findByText('Error loading prebuilt classifiers')
      ).toBeInTheDocument();
      await userEvent.click(screen.getByRole('radio', {name: /Custom classifier/}));
      expect(screen.getByRole('textbox', {name: 'Custom prompt'})).toBeInTheDocument();
    });

    it('requires a custom prompt', async () => {
      const compileMock = MockApiClient.addMockResponse({
        url: compileUrl,
        method: 'POST',
        body: compiled,
      });

      render(<NewClassifier />, options);

      await userEvent.click(
        await screen.findByRole('radio', {name: /Custom classifier/})
      );
      await userEvent.click(screen.getByRole('button', {name: 'Next'}));

      expect(
        await screen.findByText('Describe what the classifier should match')
      ).toBeInTheDocument();
      expect(compileMock).not.toHaveBeenCalled();
    });

    it('returns to the custom prompt when it has expired', async () => {
      const compileMock = MockApiClient.addMockResponse({
        url: compileUrl,
        method: 'POST',
        body: compiled,
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/classifiers/`,
        method: 'POST',
        statusCode: 400,
        body: {compileId: ["This compiled prompt doesn't exist or has expired."]},
      });

      render(<NewClassifier />, options);

      await userEvent.click(
        await screen.findByRole('radio', {name: /Custom classifier/})
      );
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Custom prompt'}),
        'refunds'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Next'}));
      await userEvent.click(
        await screen.findByRole('button', {name: 'Create classifier'})
      );

      expect(await screen.findByRole('textbox', {name: 'Custom prompt'})).toHaveValue(
        'refunds'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Next'}));
      expect(
        await screen.findByRole('textbox', {name: /Classifier title/})
      ).toBeInTheDocument();
      expect(compileMock).toHaveBeenCalledTimes(2);
    });
  });

  it('hides custom classifiers without the feature', async () => {
    renderPage({project: '1'});

    expect(await screen.findByRole('radio', {name: /Tool failure/})).toBeInTheDocument();
    expect(
      screen.queryByRole('radio', {name: /Custom classifier/})
    ).not.toBeInTheDocument();
  });
});
