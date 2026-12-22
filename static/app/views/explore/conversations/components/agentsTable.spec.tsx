import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {ProjectKeysFixture} from 'sentry-fixture/projectKeys';

import {act, render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {useConversations} from 'sentry/views/explore/conversations/hooks/useConversations';

import {
  AgentsTable,
  LLM_CALLS_DEFAULT_SEARCH,
  LLM_CALLS_SAVED_QUERY,
} from './agentsTable';

const organization = OrganizationFixture();
const project = ProjectFixture({id: '1'});

const conversationsResult = {
  data: [],
  cursor: undefined,
  count: undefined,
  maxCount: undefined,
  isFetching: false,
  error: null,
  refetch: jest.fn(),
  pageLinks: undefined,
  setCursor: jest.fn(),
  unsetCursor: jest.fn(),
  isDirectHit: false,
  sort: '-conversation.age',
  setSort: jest.fn(),
} satisfies ReturnType<typeof useConversations>;

describe('AgentsTable', () => {
  beforeEach(() => {
    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [Number(project.id)],
      environments: [],
      datetime: {period: '14d', start: null, end: null, utc: null},
    });
    ProjectsStore.loadInitialData([project]);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/validate/`,
      body: {
        dataset: [],
        environment: [],
        field: [],
        orderby: [],
        projects: [],
        query: {error: null, fields: [], valid: true},
        valid: true,
      },
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/`,
      body: [],
    });
  });

  afterEach(() => {
    act(() => ProjectsStore.reset());
    MockApiClient.clearMockResponses();
  });

  it('uses the LLM Calls saved query columns for agent spans', async () => {
    const spansRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: [], meta: {dataScanned: 'full'}},
    });

    render(
      <AgentsTable
        activeTab="spans"
        conversations={conversationsResult}
        hasAgenticSpans
        hasConversations={false}
        onConversationOnboardingDismiss={jest.fn()}
        onTabChange={jest.fn()}
      />,
      {
        organization,
        initialRouterConfig: {
          location: {pathname: `/organizations/${organization.slug}/explore/agents/`},
        },
      }
    );

    expect(await screen.findByTestId('spans-table')).toBeInTheDocument();
    expect(
      await screen.findByRole('heading', {name: 'No results found'})
    ).toBeInTheDocument();
    expect(screen.getByRole('tab', {name: 'LLM Calls'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    await waitFor(() =>
      expect(spansRequest).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/events/`,
        expect.objectContaining({
          query: expect.objectContaining({
            field: expect.arrayContaining(LLM_CALLS_SAVED_QUERY.fields),
            query: `(${LLM_CALLS_SAVED_QUERY.query}) and (${LLM_CALLS_DEFAULT_SEARCH})`,
          }),
        })
      )
    );
    expect(spansRequest).not.toHaveBeenCalledWith(
      `/organizations/${organization.slug}/events/`,
      expect.objectContaining({
        query: expect.objectContaining({field: expect.arrayContaining(['span.name'])}),
      })
    );
  });

  it('shows the number of matching LLM calls on every page', async () => {
    const flaggedOrganization = OrganizationFixture({features: ['agents-table-counts']});
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {
        data: [
          {id: 'span-1', timestamp: '2026-01-01T00:00:00+00:00'},
          {id: 'span-2', timestamp: '2026-01-01T00:00:00+00:00'},
        ],
        meta: {dataScanned: 'full'},
      },
      headers: {
        Link: '<https://example.com/>; rel="previous"; results="true"; cursor="0:0:1"',
      },
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: [{'count(span.duration)': 1234}]},
      match: [
        MockApiClient.matchQuery({
          field: ['count(span.duration)'],
          query: `(${LLM_CALLS_SAVED_QUERY.query}) and (${LLM_CALLS_DEFAULT_SEARCH})`,
          // The table is on its second page, but the count has only one row
          cursor: '',
        }),
      ],
    });

    render(
      <AgentsTable
        activeTab="spans"
        conversations={conversationsResult}
        hasAgenticSpans
        hasConversations={false}
        onConversationOnboardingDismiss={jest.fn()}
        onTabChange={jest.fn()}
      />,
      {
        organization: flaggedOrganization,
        initialRouterConfig: {
          location: {
            pathname: `/organizations/${organization.slug}/explore/agents/`,
            query: {cursor: '0:50:0'},
          },
        },
      }
    );

    expect(await screen.findByText('51-52 of 1,234')).toBeInTheDocument();
  });
});

describe('AgentsTable onboarding', () => {
  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it.each([
    {
      features: ['agent-handoff-empty-states-agent-tracing'],
      waiting: "Waiting for this project's first conversation",
    },
    {features: [], waiting: 'Listening for your first conversation...'},
  ])(
    'shows "$waiting" on the Conversations tab without conversations',
    async ({features, waiting}) => {
      const flaggedOrganization = OrganizationFixture({features});
      const nodeProject = ProjectFixture({id: '2', slug: 'node-app', platform: 'node'});
      ProjectsStore.loadInitialData([nodeProject]);
      PageFiltersStore.onInitializeUrlState({
        projects: [Number(nodeProject.id)],
        environments: [],
        datetime: {period: '14d', start: null, end: null, utc: null},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${flaggedOrganization.slug}/events/`,
        body: {data: []},
      });
      MockApiClient.addMockResponse({
        url: `/projects/${flaggedOrganization.slug}/${nodeProject.slug}/keys/`,
        body: ProjectKeysFixture(),
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${flaggedOrganization.slug}/sdks/`,
        body: {},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${flaggedOrganization.slug}/sdk-updates/`,
        body: [],
      });

      render(
        <AgentsTable
          activeTab="conversations"
          conversations={conversationsResult}
          hasAgenticSpans
          hasConversations={false}
          onConversationOnboardingDismiss={jest.fn()}
          onTabChange={jest.fn()}
        />,
        {organization: flaggedOrganization}
      );

      expect(await screen.findByText(waiting)).toBeInTheDocument();
    }
  );
});
