import {useEffect, useState} from 'react';
import {destroyAnnouncer} from '@react-aria/live-announcer';
import {QueryClientProvider} from '@tanstack/react-query';

import {initializeOrg} from 'sentry-test/initializeOrg';
import {makeTestQueryClient} from 'sentry-test/queryClient';
import {
  act,
  cleanup,
  render,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import type {FeedbackIntegration} from 'sentry/components/feedbackButton/useFeedbackSDKIntegration';
import {SearchQueryBuilder} from 'sentry/components/searchQueryBuilder';
import {
  SearchQueryBuilderProvider,
  useSearchQueryBuilderAI,
} from 'sentry/components/searchQueryBuilder/context';
import * as analytics from 'sentry/utils/analytics';
import {harnessMessagesApiOptions} from 'sentry/utils/seer/harnessV2';
import {GlobalFeedbackForm} from 'sentry/utils/useFeedbackForm';
import {
  AsyncSDKIntegrationContextProvider,
  useAsyncSDKIntegrationStore,
} from 'sentry/views/app/asyncSDKIntegrationProvider';

import {AiQueryProvider} from './aiQueryContext';
import {AskSeerPollingComboBox} from './askSeerPollingComboBox';
import type {AskSeerSearchQuery, AskSeerStrategy} from './types';
import {mapSeerResponseItem, transformSeerResponse} from './useSeerComboBoxSetup';

const defaultProviderProps = {
  enableAISearch: true,
  filterKeys: {},
  getTagValues: () => Promise.resolve([]),
  initialQuery: '',
  searchSource: 'test',
};

const feedbackIntegration = {
  createForm: jest.fn(() => ({
    appendToDom: jest.fn(),
    open: jest.fn(),
    close: jest.fn(),
    removeFromDom: jest.fn(),
  })),
} as unknown as FeedbackIntegration;

function FeedbackProvider({children}: {children: React.ReactNode}) {
  return (
    <AsyncSDKIntegrationContextProvider>
      <InstallFeedbackIntegration />
      <GlobalFeedbackForm>{children}</GlobalFeedbackForm>
    </AsyncSDKIntegrationContextProvider>
  );
}

function InstallFeedbackIntegration() {
  const {setState} = useAsyncSDKIntegrationStore();

  useEffect(() => {
    setState({Feedback: feedbackIntegration});
  }, [setState]);

  return null;
}

function renderPollingComboBox(
  withFeedback = true,
  fallbackMutationOptions?: React.ComponentProps<
    typeof AskSeerPollingComboBox
  >['fallbackMutationOptions']
) {
  const {organization} = initializeOrg({
    organization: {
      hideAiFeatures: false,
      features: ['explore-interpolation-and-smoothing', 'seer-assisted-query-codemode'],
    },
  });

  render(
    <AiQueryProvider strategy="Traces">
      <SearchQueryBuilderProvider {...defaultProviderProps}>
        <AskSeerPollingComboBox
          initialQuery=""
          projectIds={[]}
          strategy="Traces"
          applySeerSearchQuery={() => {}}
          fallbackMutationOptions={fallbackMutationOptions}
        />
      </SearchQueryBuilderProvider>
    </AiQueryProvider>,
    withFeedback ? {organization, additionalWrapper: FeedbackProvider} : {organization}
  );

  return {organization};
}

async function submitQuery() {
  const input = await screen.findByRole('combobox', {
    name: 'Ask Seer with Natural Language',
  });
  await userEvent.type(input, 'find slow spans{Enter}');
}

describe('AskSeerPollingComboBox loading state', () => {
  beforeEach(() => {
    destroyAnnouncer();
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/start/',
      method: 'POST',
      body: new Promise(() => {}),
    });
  });

  it('shows the loading status', async () => {
    renderPollingComboBox();
    await submitQuery();

    expect(await screen.findByRole('status')).toHaveTextContent("I'm on it...");
    expect(screen.getByTestId('loading-indicator')).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Give Feedback'})).not.toBeInTheDocument();
  });
});

describe('AskSeerPollingComboBox results', () => {
  beforeEach(() => {
    destroyAnnouncer();
    MockApiClient.clearMockResponses();
  });

  it.each<{
    chartType: number;
    reason: string;
    strategy: AskSeerStrategy;
    yAxes: string[];
  }>([
    {
      strategy: 'Issues',
      chartType: 1,
      yAxes: ['count()'],
      reason: 'Chart transformations are not available for this search.',
    },
    {
      strategy: 'Traces',
      chartType: 3,
      yAxes: ['count()'],
      reason: 'Chart transformations are not supported on heatmaps.',
    },
    {
      strategy: 'Metrics',
      chartType: 1,
      yAxes: ['count()', 'equation|1 + 2'],
      reason:
        'This suggestion combines equations and other metric charts. Ask Seer for separate suggestions.',
    },
  ])(
    'rejects unsupported $strategy transformations with chart=$chartType',
    async ({strategy, chartType, yAxes, reason}) => {
      const apply = jest.fn();
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/search-agent/start/',
        method: 'POST',
        body: {run_id: 1},
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/search-agent/state/1/',
        body: {
          session: {
            status: 'completed',
            final_response: {
              query: '',
              visualizations: [
                {chartType, yAxes, transformations: ['fill(locf)', 'smooth(sma,5)']},
              ],
            },
          },
        },
      });
      const {organization} = initializeOrg({
        organization: {
          features: [
            'explore-interpolation-and-smoothing',
            'seer-assisted-query-codemode',
          ],
        },
      });
      render(
        <AiQueryProvider strategy={strategy}>
          <SearchQueryBuilderProvider {...defaultProviderProps}>
            <AskSeerPollingComboBox
              initialQuery=""
              projectIds={[]}
              strategy={strategy}
              applySeerSearchQuery={apply}
            />
          </SearchQueryBuilderProvider>
        </AiQueryProvider>,
        {organization}
      );
      await submitQuery();
      expect(await screen.findByText(reason)).toBeInTheDocument();
      expect(screen.queryByRole('option')).not.toBeInTheDocument();
      await userEvent.keyboard('{ArrowDown}{Enter}');
      expect(apply).not.toHaveBeenCalled();
    }
  );

  it('regenerates results when feedback is unavailable', async () => {
    const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
    const startRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/start/',
      method: 'POST',
      body: {run_id: 123},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/state/123/',
      body: {
        session: {
          status: 'completed',
          current_step: null,
          completed_steps: [],
          final_response: {query: 'span.duration:>30s'},
        },
      },
    });
    const {organization} = renderPollingComboBox(false);

    await submitQuery();
    const regenerateButton = await screen.findByRole('button', {name: 'Generate again'});
    expect(regenerateButton).toBeEnabled();
    expect(screen.getByText('Filter')).toBeInTheDocument();
    expect(
      screen.queryByText('Do any of these look right to you?')
    ).not.toBeInTheDocument();

    const input = screen.getByRole('combobox', {name: 'Ask Seer with Natural Language'});
    await userEvent.clear(input);
    expect(regenerateButton).toBeEnabled();

    await userEvent.click(regenerateButton);

    expect(screen.queryByRole('button', {name: 'Give Feedback'})).not.toBeInTheDocument();
    expect(startRequest).toHaveBeenCalledTimes(2);
    expect(trackAnalyticsSpy).toHaveBeenCalledWith('ai_query.regenerated', {
      organization,
      area: '',
      natural_language_query: 'find slow spans',
    });
  });

  it('sends the search_bar referrer to the start endpoint', async () => {
    const startRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/start/',
      method: 'POST',
      body: {run_id: 123},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/state/123/',
      body: {
        session: {
          status: 'completed',
          current_step: null,
          completed_steps: [],
          final_response: {query: 'span.duration:>30s'},
        },
      },
    });
    renderPollingComboBox(false);

    await submitQuery();

    await waitFor(() =>
      expect(startRequest).toHaveBeenCalledWith(
        '/organizations/org-slug/search-agent/start/',
        expect.objectContaining({data: expect.objectContaining({referrer: 'search_bar'})})
      )
    );
  });

  describe('Assisted Query proxy polling', () => {
    beforeEach(() => {
      jest.useFakeTimers();
    });

    afterEach(async () => {
      try {
        cleanup();
        await act(() => jest.runOnlyPendingTimersAsync());
      } finally {
        jest.useRealTimers();
      }
    });

    it('backs off when the proxy throttles polling and applies the completed suggestion', async () => {
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      const queryClient = makeTestQueryClient();
      const conversationId = 'conv_abc123';
      const startUrl = '/organizations/org-slug/agents/assisted_query/conversations/';
      const messagesUrl = `${startUrl}${conversationId}/messages/`;
      const startRequest = MockApiClient.addMockResponse({
        url: startUrl,
        method: 'POST',
        statusCode: 201,
        body: {conversation: {id: conversationId}},
      });
      const messages = [
        {
          content: [
            {
              type: 'tool_result',
              structuredContent: {
                assisted_query_result: {
                  responses: [{query: 'span.duration:>30s'}],
                  unsupported_reason: null,
                },
              },
            },
          ],
        },
      ];
      const pendingRequest = MockApiClient.addMockResponse({
        url: messagesUrl,
        body: {messages, queuedMessages: []},
      });
      const {organization} = initializeOrg({
        organization: {
          features: [
            'enable-harness-v2',
            'explore-interpolation-and-smoothing',
            'seer-assisted-query-cross-event-explorer',
            'seer-explorer',
            'use-harness-v2-for-assisted-query',
            'visibility-explore-view',
          ],
          openMembership: true,
        },
      });
      const apply = jest.fn();
      render(
        <QueryClientProvider client={queryClient}>
          <AiQueryProvider strategy="Traces">
            <SearchQueryBuilderProvider {...defaultProviderProps}>
              <AskSeerPollingComboBox<AskSeerSearchQuery>
                initialQuery=""
                projectIds={[7]}
                strategy="Traces"
                applySeerSearchQuery={apply}
                transformResponse={response =>
                  transformSeerResponse(response, mapSeerResponseItem)
                }
              />
            </SearchQueryBuilderProvider>
          </AiQueryProvider>
        </QueryClientProvider>,
        {organization}
      );

      const input = await screen.findByRole('combobox', {
        name: 'Ask Seer with Natural Language',
      });
      await user.type(input, 'find slow spans{Enter}');
      await waitFor(() => expect(pendingRequest).toHaveBeenCalled());
      expect(startRequest).toHaveBeenCalledWith(
        startUrl,
        expect.objectContaining({
          headers: expect.objectContaining({'Idempotency-Key': expect.any(String)}),
          data: {
            message: {content: [{type: 'text', text: 'find slow spans'}]},
            parameters: expect.objectContaining({
              strategy: 'Traces',
              projectIds: [7],
              crossEvent: true,
              timezone: expect.any(String),
              transformationCapabilities: {datasets: ['spans']},
            }),
          },
        })
      );
      expect(
        screen.queryByRole('option', {name: /^Query parameters:/})
      ).not.toBeInTheDocument();

      const throttledRequest = MockApiClient.addMockResponse({
        url: messagesUrl,
        statusCode: 429,
        body: {detail: 'Rate limit exceeded'},
      });
      await act(() => jest.advanceTimersByTimeAsync(1000));
      expect(throttledRequest).toHaveBeenCalledTimes(1);
      expect(screen.getByText("I'm on it...")).toBeInTheDocument();

      const completedFeed = {
        messages,
        queuedMessages: [],
        events: [{id: 'e1', type: 'run_completed'}],
      };
      const completedRequest = MockApiClient.addMockResponse({
        url: messagesUrl,
        body: completedFeed,
      });
      await act(() => jest.advanceTimersByTimeAsync(1000));
      expect(completedRequest).not.toHaveBeenCalled();

      await act(() => jest.advanceTimersByTimeAsync(4000));
      await screen.findByRole('option', {name: /^Query parameters:/});
      await user.keyboard('{ArrowDown}{Enter}');
      expect(apply).toHaveBeenCalledWith(
        expect.objectContaining({query: 'span.duration:>30s'}),
        conversationId
      );
      const {queryKey} = harnessMessagesApiOptions(
        organization.slug,
        'assisted_query',
        conversationId
      );
      expect(queryClient.getQueryData(queryKey)).toMatchObject({json: completedFeed});
    });
  });

  it('shows result feedback in the footer and submits per-axis transformations', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/start/',
      method: 'POST',
      body: {run_id: 123},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/state/123/',
      body: {
        session: {
          status: 'completed',
          current_step: null,
          completed_steps: [],
          final_response: {
            query: 'span.duration:>30s',
            visualizations: [
              {yAxes: ['count()'], transformations: ['fill(locf)', 'smooth(sma,5)']},
              {yAxes: ['count()'], transformations: ['smooth(ema)']},
            ],
          },
        },
      },
    });
    renderPollingComboBox();

    await submitQuery();

    expect(await screen.findByText('How did we do?')).toBeInTheDocument();
    expect(
      screen.queryByText('We loaded the results. Does this look right?')
    ).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Generate again'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: /Query parameters:/})).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Give Feedback'}));
    expect(feedbackIntegration.createForm).toHaveBeenLastCalledWith(
      expect.objectContaining({
        tags: expect.objectContaining({
          'feedback.raw_result': JSON.stringify({
            query: 'span.duration:>30s',
            visualizations: [
              {yAxes: ['count()'], transformations: ['fill(locf)', 'smooth(sma,5)']},
              {yAxes: ['count()'], transformations: ['smooth(ema)']},
            ],
          }),
        }),
      })
    );
  });

  it('does not autofocus the query builder after applying a selected query', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/start/',
      method: 'POST',
      body: {run_id: 123},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/state/123/',
      body: {
        session: {
          status: 'completed',
          current_step: null,
          completed_steps: [],
          final_response: {query: 'span.duration:>30s'},
        },
      },
    });
    const {organization} = initializeOrg({organization: {hideAiFeatures: false}});

    function TestComponent() {
      const [query, setQuery] = useState('');
      const {displayAskSeer, setDisplayAskSeer} = useSearchQueryBuilderAI();

      useEffect(() => {
        setDisplayAskSeer(true);
      }, [setDisplayAskSeer]);

      if (displayAskSeer) {
        return (
          <AskSeerPollingComboBox
            initialQuery=""
            projectIds={[]}
            strategy="Traces"
            applySeerSearchQuery={item => setQuery(item.query ?? '')}
          />
        );
      }

      return (
        <SearchQueryBuilder {...defaultProviderProps} autoFocus initialQuery={query} />
      );
    }

    render(
      <SearchQueryBuilderProvider {...defaultProviderProps}>
        <TestComponent />
      </SearchQueryBuilderProvider>,
      {organization}
    );

    await submitQuery();
    await screen.findByRole('option', {name: /^Query parameters:/});
    await userEvent.keyboard('{ArrowDown}{Enter}');

    const queryBuilderInputs = await screen.findAllByRole('combobox', {
      name: 'Add a search term',
    });
    expect(queryBuilderInputs).not.toContain(document.activeElement);
    expect(screen.getByRole('grid')).not.toHaveFocus();
  });
});

describe('AskSeerPollingComboBox error state', () => {
  beforeEach(() => {
    destroyAnnouncer();
    MockApiClient.clearMockResponses();
  });

  it('renders the error actions and retries the failed search', async () => {
    const startRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/start/',
      method: 'POST',
      body: {run_id: 123},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/state/123/',
      body: {session: {status: 'error', current_step: null, completed_steps: []}},
    });
    renderPollingComboBox();

    await submitQuery();

    expect(
      await screen.findByText('Seer failed to process your search. Please try again.')
    ).toBeInTheDocument();
    expect(screen.getByRole('img', {name: 'Error'})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Give Feedback'})).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Try again'}));

    await waitFor(() => expect(startRequest).toHaveBeenCalledTimes(2));
  });

  it('shows why access was denied when the start request is forbidden', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/start/',
      method: 'POST',
      statusCode: 403,
      body: {detail: 'AI features are disabled for this organization.'},
    });
    const fallbackMutationFn = jest.fn();
    renderPollingComboBox(true, {mutationFn: fallbackMutationFn});

    await submitQuery();

    // Shown both in the toast and in the combobox error header
    expect(
      await screen.findAllByText('AI features are disabled for this organization.')
    ).toHaveLength(2);
    expect(screen.getByRole('img', {name: 'Error'})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Try again'})).toBeInTheDocument();
    expect(fallbackMutationFn).not.toHaveBeenCalled();
  });

  it('shows an error instead of loading forever when polling fails', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/start/',
      method: 'POST',
      body: {run_id: 123},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/state/123/',
      statusCode: 500,
      body: {detail: 'Failed to fetch run state'},
    });
    renderPollingComboBox();

    await submitQuery();

    expect(
      await screen.findByText('Seer failed to process your search. Please try again.')
    ).toBeInTheDocument();
    expect(screen.queryByTestId('loading-indicator')).not.toBeInTheDocument();
  });

  it('explains when Seer returns no queries', async () => {
    const startRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/start/',
      method: 'POST',
      body: {run_id: 123},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/state/123/',
      body: {
        session: {
          status: 'completed',
          current_step: null,
          completed_steps: [],
          final_response: null,
        },
      },
    });
    renderPollingComboBox();

    await submitQuery();

    expect(
      await screen.findByText(
        "Seer couldn't turn that into a search. Try rephrasing your question."
      )
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Give Feedback'})).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Generate again'}));

    await waitFor(() => expect(startRequest).toHaveBeenCalledTimes(2));
  });
});
