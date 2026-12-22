import {OrganizationFixture} from 'sentry-fixture/organization';

import {dragHandle} from 'sentry-test/dragMove';
import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {COL_WIDTH_MINIMUM, COL_WIDTH_UNDEFINED} from '@sentry/scraps/table';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {useConversations} from 'sentry/views/explore/conversations/hooks/useConversations';

import {
  collapseToolsColumnWhenUnused,
  ConversationsTable,
  getConversationTimeSpan,
  getUserDisplayName,
  getVisibleToolCount,
  parseStoredColumnWidths,
} from './conversationsTable';

const COLUMN_WIDTHS_STORAGE_KEY = 'conversation-table-column-widths';

const BASE_CONVERSATION = {
  conversationId: 'conv-1',
  endTimestamp: 2000,
  errors: 0,
  firstInput: null,
  generationDuration: 5000,
  lastOutput: null,
  inputTokens: 10,
  outputTokens: 20,
  llmCalls: 3,
  projectId: null,
  startTimestamp: 1000,
  timeSpan: 1000,
  title: null,
  toolCalls: 0,
  toolErrors: 0,
  toolNames: [],
  totalCost: null,
  totalTokens: 100,
  traceCount: 1,
  traceIds: ['trace-1'],
  user: null,
};

const organization = OrganizationFixture();

function mockConversations(body: Array<Record<string, unknown>>) {
  return MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/agents/conversations/`,
    body,
  });
}

function TestConversationsTable() {
  const conversations = useConversations({withCount: true});
  return <ConversationsTable conversations={conversations} />;
}

function renderTable() {
  return render(<TestConversationsTable />, {organization});
}

describe('ConversationsTable', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    localStorage.clear();
    act(() => {
      PageFiltersStore.reset();
      PageFiltersStore.init();
    });
  });

  it('updates its table cursor while preserving unrelated query filters', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/agents/conversations/`,
      body: [{...BASE_CONVERSATION, title: 'Paginated conversation'}],
      headers: {
        Link: '<https://example.com/next>; rel="next"; results="true"; cursor="next-conversation"',
      },
    });
    const {router} = render(<TestConversationsTable />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: '/conversations/',
          query: {environment: ['production', 'staging']},
        },
      },
    });
    await screen.findByText('Paginated conversation');
    await userEvent.click(screen.getByRole('button', {name: 'Next'}));
    await waitFor(() => {
      expect(router.location.query).toEqual({
        environment: ['production', 'staging'],
        tableCursor: 'next-conversation',
      });
    });
    expect(router.location.pathname).toBe('/conversations/');
  });

  describe('with table counts', () => {
    const flaggedOrganization = OrganizationFixture({features: ['agents-table-counts']});
    const NEXT_PAGE =
      '<https://example.com/>; rel="next"; results="true"; cursor="0:100:0"';
    const NO_NEXT_PAGE =
      '<https://example.com/>; rel="next"; results="false"; cursor="0:100:0"';

    it.each([
      {count: 1234, caption: '51-52 of 1,234'},
      {count: 10_000, caption: '51-52 of 10,000+'},
    ])('shows "$caption" when more pages follow', async ({count, caption}) => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/agents/conversations/`,
        body: [BASE_CONVERSATION, {...BASE_CONVERSATION, conversationId: 'conv-2'}],
        headers: {Link: NEXT_PAGE},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/agents/conversations-count/`,
        body: {count, maxCount: 10_000},
        match: [MockApiClient.matchQuery({query: 'conversation.messages:>2'})],
      });

      render(<TestConversationsTable />, {
        organization: flaggedOrganization,
        initialRouterConfig: {
          location: {
            pathname: '/',
            query: {query: 'conversation.messages:>2', tableCursor: '0:50:0'},
          },
        },
      });

      expect(await screen.findByText(caption)).toBeInTheDocument();
    });

    it('takes the count from the last page without another request', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/agents/conversations/`,
        body: [BASE_CONVERSATION, {...BASE_CONVERSATION, conversationId: 'conv-2'}],
        headers: {Link: NO_NEXT_PAGE},
      });
      const countRequest = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/agents/conversations-count/`,
        body: {count: 999, maxCount: 10_000},
      });

      render(<TestConversationsTable />, {
        organization: flaggedOrganization,
        initialRouterConfig: {location: {pathname: '/', query: {tableCursor: '0:50:0'}}},
      });

      expect(await screen.findByText('51-52 of 52')).toBeInTheDocument();
      expect(countRequest).not.toHaveBeenCalled();
    });
  });

  it('renders the shared no-data state when there are no conversations', async () => {
    mockConversations([]);

    renderTable();

    expect(
      await screen.findByRole('heading', {name: 'No results found'})
    ).toBeInTheDocument();
  });

  it('renders the AI-generated title when present', async () => {
    mockConversations([
      {
        ...BASE_CONVERSATION,
        title: 'Summarize Q2 revenue trends',
        firstInput: 'can you look at revenue',
      },
    ]);

    renderTable();

    expect(await screen.findByText('Summarize Q2 revenue trends')).toBeInTheDocument();
  });

  it('falls back to the first input message when there is no title', async () => {
    mockConversations([
      {...BASE_CONVERSATION, title: null, firstInput: 'Debug failing auth middleware'},
    ]);

    renderTable();

    expect(await screen.findByText('Debug failing auth middleware')).toBeInTheDocument();
  });

  it('flattens markdown and tags in the title to plain text', async () => {
    mockConversations([{...BASE_CONVERSATION, title: '# Summarize <b>Q2</b> revenue'}]);

    renderTable();

    expect(await screen.findByText('Summarize Q2 revenue')).toBeInTheDocument();
  });

  it('shows the placeholder when the first message flattens to nothing', async () => {
    mockConversations([{...BASE_CONVERSATION, title: null, firstInput: '```\n```'}]);

    renderTable();

    expect(await screen.findByText('Untitled conversation')).toBeInTheDocument();
  });

  it('renders the user identity', async () => {
    mockConversations([
      {
        ...BASE_CONVERSATION,
        title: 'A conversation',
        user: {id: '1', email: 'sarah@example.com', username: null, ip_address: null},
      },
    ]);

    renderTable();

    expect(await screen.findByText('sarah@example.com')).toBeInTheDocument();
  });

  it('uses the conversation timespan', () => {
    expect(getConversationTimeSpan({...BASE_CONVERSATION, timeSpan: 420_000})).toBe(
      420_000
    );
  });

  it('uses generation duration for a single span with no elapsed timespan', () => {
    expect(
      getConversationTimeSpan({
        ...BASE_CONVERSATION,
        timeSpan: 0,
        generationDuration: 750,
      })
    ).toBe(750);
  });

  it('uses the user ID when no other identifying fields are available', () => {
    expect(
      getUserDisplayName({id: '123', email: null, username: null, ip_address: null})
    ).toBe('123');
  });

  it('renders tool tags', async () => {
    mockConversations([
      {
        ...BASE_CONVERSATION,
        title: 'A conversation',
        toolNames: ['get_issue_details', 'execute_query'],
      },
    ]);

    renderTable();

    // Tags render both in the visible row and the hidden measurement layer, so
    // there is more than one match. Overflow math is layout-dependent and is
    // covered by the getVisibleToolCount unit tests below.
    expect((await screen.findAllByText('get_issue_details')).length).toBeGreaterThan(0);
    expect(screen.getAllByText('execute_query').length).toBeGreaterThan(0);
  });

  it('shows the classifiers that a conversation matches', async () => {
    const classifier = {
      classifierId: '1',
      name: 'User frustration',
      resultAttribute: 'user_frustration',
      outputType: 'binary',
      label: 'true',
    };
    mockConversations([
      {
        ...BASE_CONVERSATION,
        classifiers: [classifier, {...classifier, name: 'Agent refused', label: 'false'}],
      },
    ]);

    render(<TestConversationsTable />, {
      organization: OrganizationFixture({features: ['classifiers-ui']}),
    });

    // The tag also renders in the hidden measurement layer.
    expect(await screen.findAllByText('User frustration')).not.toHaveLength(0);
    expect(screen.getByRole('columnheader', {name: 'Classifiers'})).toBeInTheDocument();
    expect(screen.queryByText('Agent refused')).not.toBeInTheDocument();
  });

  it('stretches the conversation column to fill available space', async () => {
    mockConversations([{...BASE_CONVERSATION, title: 'A conversation'}]);

    renderTable();

    await screen.findByText('A conversation');

    expect(screen.getByTestId('grid-editable').style.gridTemplateColumns).toContain(
      `minmax(${COL_WIDTH_MINIMUM}px, 1fr)`
    );
  });

  it('keeps the tools column at full width when a conversation has tools', async () => {
    mockConversations([
      {...BASE_CONVERSATION, title: 'With tools', toolNames: ['execute_query']},
    ]);

    renderTable();

    await screen.findByText('With tools');

    // The tools column keeps its default 220px width in the grid template.
    expect(screen.getByTestId('grid-editable').style.gridTemplateColumns).toContain(
      '220px'
    );
  });

  it('collapses the tools column when no conversation has tools', async () => {
    mockConversations([{...BASE_CONVERSATION, title: 'No tools', toolNames: []}]);

    renderTable();

    await screen.findByText('No tools');

    // The default 220px tools width is dropped so the space goes to the
    // flexible conversation column.
    expect(screen.getByTestId('grid-editable').style.gridTemplateColumns).not.toContain(
      '220px'
    );
  });

  it('restores a persisted column width', async () => {
    localStorage.setItem(
      COLUMN_WIDTHS_STORAGE_KEY,
      JSON.stringify({conversation: 300, tools: 400})
    );
    mockConversations([
      {...BASE_CONVERSATION, title: 'With tools', toolNames: ['execute_query']},
    ]);

    renderTable();

    await screen.findByText('With tools');

    const template = screen.getByTestId('grid-editable').style.gridTemplateColumns;
    expect(template).toContain('300px');
    expect(template).toContain('400px');
    expect(template).not.toContain('220px');
    expect(template).not.toContain('1fr');
  });

  it('keeps a persisted tools width when no conversation has tools', async () => {
    localStorage.setItem(COLUMN_WIDTHS_STORAGE_KEY, JSON.stringify({tools: 400}));
    mockConversations([{...BASE_CONVERSATION, title: 'No tools', toolNames: []}]);

    renderTable();

    await screen.findByText('No tools');

    // Only a tools column still at its default width collapses; a width the
    // user chose is respected across reloads.
    expect(screen.getByTestId('grid-editable').style.gridTemplateColumns).toContain(
      '400px'
    );
  });

  it('persists a column width when the user resizes it', async () => {
    mockConversations([
      {...BASE_CONVERSATION, title: 'With tools', toolNames: ['execute_query']},
    ]);

    renderTable();

    await screen.findByText('With tools');

    // Columns measure 0px in jsdom, so the committed width is the drag distance.
    dragHandle(screen.getByRole('separator', {name: 'Tools'}), {from: 0, to: 300});

    await waitFor(() => {
      const stored = localStorage.getItem(COLUMN_WIDTHS_STORAGE_KEY);
      expect(stored && JSON.parse(stored)).toEqual({tools: 300});
    });
  });

  it('restores the flexible conversation column after resetting its resize handle', async () => {
    localStorage.setItem(COLUMN_WIDTHS_STORAGE_KEY, JSON.stringify({conversation: 300}));
    mockConversations([{...BASE_CONVERSATION, title: 'A conversation'}]);

    renderTable();

    await screen.findByText('A conversation');

    // Double-clicking the resize handle resets the column to
    // COL_WIDTH_UNDEFINED, which should restore the flexible track rather
    // than leaving the column stuck at a fixed width.
    await userEvent.dblClick(screen.getByRole('separator', {name: 'Conversation'}));

    await waitFor(() => {
      expect(screen.getByTestId('grid-editable').style.gridTemplateColumns).toContain(
        `minmax(${COL_WIDTH_MINIMUM}px, 1fr)`
      );
    });
  });

  it('sorts by supported headers', async () => {
    const request = mockConversations([
      {...BASE_CONVERSATION, title: 'Sortable conversation'},
    ]);

    renderTable();

    await screen.findByText('Sortable conversation');
    expect(screen.getByRole('columnheader', {name: 'Age'})).toHaveAttribute(
      'aria-sort',
      'descending'
    );
    expect(screen.queryByRole('button', {name: 'Conversation'})).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Tools'})).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Timespan'}));

    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/agents/conversations/`,
        expect.objectContaining({
          query: expect.objectContaining({sort: ['-conversation.timeSpan']}),
        })
      )
    );
    await waitFor(() =>
      expect(screen.getByRole('columnheader', {name: 'Timespan'})).toHaveAttribute(
        'aria-sort',
        'descending'
      )
    );
  });

  it('navigates to the conversation detail on row click', async () => {
    mockConversations([{...BASE_CONVERSATION, title: 'Open me'}]);

    const {router} = renderTable();

    await userEvent.click(await screen.findByText('Open me'));

    await waitFor(() => {
      expect(router.location.pathname).toContain('conv-1');
    });
  });

  it('opens the conversation in a new tab on cmd/ctrl+click', async () => {
    mockConversations([{...BASE_CONVERSATION, title: 'Open me'}]);

    const openSpy = jest.spyOn(window, 'open').mockReturnValue(null);

    const user = userEvent.setup();
    const {router} = renderTable();
    const initialPath = router.location.pathname;

    // Hold both Meta (mac) and Control (other platforms) so the modifier is
    // detected regardless of the test platform. A single `user` instance is
    // required so the held keys carry into the click event.
    await user.keyboard('{Meta>}{Control>}');
    await user.click(await screen.findByText('Open me'));
    await user.keyboard('{/Control}{/Meta}');

    expect(openSpy).toHaveBeenCalledWith(expect.stringContaining('conv-1'), '_blank');
    // Modifier+click must not also navigate the current tab.
    expect(router.location.pathname).toBe(initialPath);

    openSpy.mockRestore();
  });

  it('opens the conversation in a new window on shift+click', async () => {
    mockConversations([{...BASE_CONVERSATION, title: 'Open me'}]);

    const openSpy = jest.spyOn(window, 'open').mockReturnValue(null);

    const user = userEvent.setup();
    const {router} = renderTable();
    const initialPath = router.location.pathname;

    await user.keyboard('{Shift>}');
    await user.click(await screen.findByText('Open me'));
    await user.keyboard('{/Shift}');

    expect(openSpy).toHaveBeenCalledWith(
      expect.stringContaining('conv-1'),
      '_blank',
      'noopener,noreferrer'
    );
    expect(router.location.pathname).toBe(initialPath);

    openSpy.mockRestore();
  });

  it('adds a cell value to the search query without opening the conversation', async () => {
    mockConversations([{...BASE_CONVERSATION, title: 'Filter me', llmCalls: 7}]);

    const {router} = renderTable();
    const initialPath = router.location.pathname;

    await screen.findByText('Filter me');
    const messagesCell = screen.getAllByRole('cell')[2]!;
    await userEvent.click(within(messagesCell).getByRole('button', {name: 'Actions'}));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Add to filter'}));

    await waitFor(() =>
      expect(router.location.query.query).toBe('conversation.messages:7')
    );
    expect(router.location.pathname).toBe(initialPath);
  });

  it('excludes a cell value from the existing search query', async () => {
    mockConversations([{...BASE_CONVERSATION, title: 'Filter me', errors: 2}]);

    const {router} = render(<TestConversationsTable />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/', query: {query: 'gen_ai.tool.name:search'}},
      },
    });

    await screen.findByText('Filter me');
    const errorsCell = screen.getAllByRole('cell')[3]!;
    await userEvent.click(within(errorsCell).getByRole('button', {name: 'Actions'}));
    await userEvent.click(
      screen.getByRole('menuitemradio', {name: 'Exclude from filter'})
    );

    await waitFor(() =>
      expect(router.location.query.query).toBe(
        'gen_ai.tool.name:search !conversation.errors:2'
      )
    );
  });

  it('filters the timespan and cost with comparisons', async () => {
    mockConversations([
      {...BASE_CONVERSATION, title: 'Filter me', timeSpan: 1500, totalCost: 0.25},
    ]);

    const {router} = renderTable();

    await screen.findByText('Filter me');
    const timeSpanCell = screen.getAllByRole('cell')[1]!;
    await userEvent.click(within(timeSpanCell).getByRole('button', {name: 'Actions'}));
    expect(
      screen.queryByRole('menuitemradio', {name: 'Add to filter'})
    ).not.toBeInTheDocument();
    await userEvent.click(
      screen.getByRole('menuitemradio', {name: 'Show values greater than'})
    );

    await waitFor(() =>
      expect(router.location.query.query).toBe('conversation.timeSpan:>1.50s')
    );

    const costCell = screen.getAllByRole('cell')[4]!;
    await userEvent.click(within(costCell).getByRole('button', {name: 'Actions'}));
    await userEvent.click(
      screen.getByRole('menuitemradio', {name: 'Show values less than'})
    );

    await waitFor(() =>
      expect(router.location.query.query).toBe(
        'conversation.timeSpan:>1.50s conversation.totalCost:<0.25'
      )
    );
  });

  it('filters on generation duration when the timespan falls back to it', async () => {
    mockConversations([
      {...BASE_CONVERSATION, title: 'Filter me', timeSpan: 0, generationDuration: 2000},
    ]);

    const {router} = renderTable();

    await screen.findByText('Filter me');
    const timeSpanCell = screen.getAllByRole('cell')[1]!;
    await userEvent.click(within(timeSpanCell).getByRole('button', {name: 'Actions'}));
    await userEvent.click(
      screen.getByRole('menuitemradio', {name: 'Show values less than'})
    );

    await waitFor(() =>
      expect(router.location.query.query).toBe('conversation.generationDuration:<2.00s')
    );
  });

  it('does not offer cell actions for a missing cost', async () => {
    mockConversations([{...BASE_CONVERSATION, title: 'Filter me', totalCost: null}]);

    renderTable();

    await screen.findByText('Filter me');
    const costCell = screen.getAllByRole('cell')[4]!;
    expect(
      within(costCell).queryByRole('button', {name: 'Actions'})
    ).not.toBeInTheDocument();
  });
});

describe('parseStoredColumnWidths', () => {
  it('keeps widths for known columns', () => {
    expect(parseStoredColumnWidths({tools: 400, age: 150})).toEqual({
      tools: 400,
      age: 150,
    });
  });

  it('drops columns it does not know about', () => {
    expect(parseStoredColumnWidths({tools: 400, retired: 400})).toEqual({tools: 400});
  });

  it('drops widths below the grid minimum', () => {
    expect(
      parseStoredColumnWidths({tools: COL_WIDTH_MINIMUM - 1, age: COL_WIDTH_UNDEFINED})
    ).toEqual({});
  });

  it('drops values that are not finite numbers', () => {
    expect(parseStoredColumnWidths({tools: '400', age: null, cost: NaN})).toEqual({});
  });

  it('returns no widths when nothing usable is stored', () => {
    expect(parseStoredColumnWidths(undefined)).toEqual({});
    expect(parseStoredColumnWidths(null)).toEqual({});
    expect(parseStoredColumnWidths('garbage')).toEqual({});
  });
});

describe('collapseToolsColumnWhenUnused', () => {
  const TOOLS_DEFAULT_WIDTH = 220;
  const columns = [
    {key: 'conversation' as const, name: 'Conversation', width: -1},
    {key: 'tools' as const, name: 'Tools', width: TOOLS_DEFAULT_WIDTH},
    {key: 'age' as const, name: 'Age', width: 110},
  ];
  const toolsWidth = (result: ReadonlyArray<{key: string; width?: number}>) =>
    result.find(column => column.key === 'tools')?.width;

  it('collapses the default-width tools column when there are no tools', () => {
    const result = collapseToolsColumnWhenUnused(columns, true);
    expect(toolsWidth(result)).toBe(COL_WIDTH_MINIMUM);
  });

  it('keeps the tools column at full width when there are tools', () => {
    const result = collapseToolsColumnWhenUnused(columns, false);
    expect(toolsWidth(result)).toBe(TOOLS_DEFAULT_WIDTH);
  });

  it('respects a user-resized tools column and does not collapse it', () => {
    const resized = columns.map(column =>
      column.key === 'tools' ? {...column, width: 420} : column
    );
    const result = collapseToolsColumnWhenUnused(resized, true);
    expect(toolsWidth(result)).toBe(420);
  });
});

describe('getVisibleToolCount', () => {
  // 5 tags of 40px each, 4px gap, and a 30px overflow badge.
  const tagWidths = [40, 40, 40, 40, 40];
  const badgeWidth = 30;
  const gap = 4;

  it('shows every tag when they all fit within the row budget', () => {
    // Two rows of ~500px each easily fit all five 40px tags.
    expect(
      getVisibleToolCount({tagWidths, badgeWidth, gap, containerWidth: 500, maxRows: 2})
    ).toBe(5);
  });

  it('reserves room for the overflow badge when tags spill past the rows', () => {
    // Each row holds two 40px tags (40 + 4 + 40 = 84 <= 100). Two rows hold
    // four, but the fifth tag would need a third row, so the badge takes the
    // last slot: 3 tags visible + "+2".
    const visible = getVisibleToolCount({
      tagWidths,
      badgeWidth,
      gap,
      containerWidth: 100,
      maxRows: 2,
    });
    expect(visible).toBe(3);
  });

  it('can collapse everything into the badge in a very narrow column', () => {
    // 20px only fits the 30px badge on its own — no tag fits alongside it.
    expect(
      getVisibleToolCount({tagWidths, badgeWidth, gap, containerWidth: 20, maxRows: 2})
    ).toBe(0);
  });
});
