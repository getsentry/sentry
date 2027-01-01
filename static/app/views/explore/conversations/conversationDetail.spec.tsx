import {ConversationFixture} from 'sentry-fixture/conversation';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  waitForElementToBeRemoved,
  within,
} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {trackAnalytics} from 'sentry/utils/analytics';
import {TopBar} from 'sentry/views/navigation/topBar';

import type {ConversationStats} from './hooks/useConversation';
import type {ConversationClassifier} from './hooks/useConversations';
import ConversationDetailPage from './conversationDetail';
import {CONVERSATIONS_SIDEBAR_LABEL} from './settings';

jest.mock('sentry/utils/analytics');

const CONVERSATION_ID = 'conv-1';

function spanFixture(overrides: Record<string, unknown>) {
  return {
    'gen_ai.conversation.id': CONVERSATION_ID,
    parent_span: 'parent-1',
    project: 'test-project',
    'project.id': 1,
    'span.status': 'ok',
    trace: 'trace-1',
    'gen_ai.operation.type': 'ai_client',
    ...overrides,
  };
}

const CONVERSATION_BODY = [
  spanFixture({
    span_id: 'span-a',
    'span.name': 'first turn',
    'precise.start_ts': 1000,
    'precise.finish_ts': 1000.5,
    'gen_ai.input.messages': JSON.stringify([{role: 'user', content: 'First?'}]),
    'gen_ai.output.messages': JSON.stringify([
      {role: 'assistant', content: 'First answer'},
    ]),
  }),
  spanFixture({
    span_id: 'span-b',
    'span.name': 'second turn',
    'precise.start_ts': 2000,
    'precise.finish_ts': 2000.5,
    'gen_ai.input.messages': JSON.stringify([{role: 'user', content: 'Second?'}]),
    'gen_ai.output.messages': JSON.stringify([
      {role: 'assistant', content: 'Second answer'},
    ]),
  }),
];

const DEFAULT_STATS: ConversationStats = {
  cacheReadTokens: 0,
  cacheWriteTokens: 0,
  endTimestamp: 2_000_000,
  errors: 0,
  errorToolNames: [],
  generationDuration: 1000,
  inputTokens: 0,
  llmCalls: 2,
  usageByModel: [],
  outputTokens: 0,
  reasoningTokens: 0,
  startTimestamp: 1_000_000,
  toolCalls: 0,
  toolErrors: 0,
  toolNames: [],
  totalCost: 0,
  totalTokens: 0,
};

function mockApis(
  title: string | null = null,
  spans: Array<Record<string, unknown>> = CONVERSATION_BODY,
  statOverrides: Partial<ConversationStats> = {},
  {
    cursor,
    nextCursor,
    classifiers,
    conversationTree,
  }: {
    classifiers?: ConversationClassifier[];
    conversationTree?: string;
    cursor?: string;
    nextCursor?: string;
  } = {}
) {
  const url = `/organizations/org-slug/agents/conversations/${CONVERSATION_ID}/`;
  const request = MockApiClient.addMockResponse({
    url,
    match: [MockApiClient.matchQuery({cursor})],
    body: {
      conversationId: CONVERSATION_ID,
      title,
      spans,
      stats: {...DEFAULT_STATS, ...statOverrides},
      classifiers,
      conversationTree,
    },
    headers: nextCursor
      ? {
          Link: `<${url}?cursor=${nextCursor}>; rel="next"; results="true"; cursor="${nextCursor}"`,
        }
      : undefined,
  });
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/trace-items/attributes/',
    body: [],
  });
  MockApiClient.addMockResponse({url: '/organizations/org-slug/projects/', body: []});
  return request;
}

function renderPage(features: string[] = [], query?: Record<string, string>) {
  return render(
    <TopBar.Slot.Provider>
      <TopBar />
      <ConversationDetailPage />
    </TopBar.Slot.Provider>,
    {
      organization: OrganizationFixture({features}),
      initialRouterConfig: {
        route: '/organizations/:orgId/explore/agents/conversations/:conversationId/',
        location: {
          pathname: `/organizations/org-slug/explore/agents/conversations/${CONVERSATION_ID}/`,
          query,
        },
      },
    }
  );
}

describe('ConversationDetailPage span default selection', () => {
  let clientWidth: jest.SpyInstance;

  beforeEach(() => {
    clientWidth = jest
      .spyOn(Element.prototype, 'clientWidth', 'get')
      .mockReturnValue(1200);
    // jsdom implements neither scroll API the view relies on.
    Element.prototype.scrollTo = jest.fn();
    Element.prototype.scrollIntoView = jest.fn();
    MockApiClient.clearMockResponses();
    act(() => {
      PageFiltersStore.reset();
      PageFiltersStore.init();
    });
    mockApis();
    Object.assign(navigator, {
      clipboard: {writeText: jest.fn().mockResolvedValue(undefined)},
    });
  });

  afterEach(() => {
    clientWidth.mockRestore();
  });

  it('tracks switching between the transcript and timeline tabs', async () => {
    renderPage();
    expect(await screen.findByText('First answer')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', {name: 'Timeline'}));
    expect(trackAnalytics).toHaveBeenCalledWith(
      'conversations.detail.tab-switch',
      expect.objectContaining({fromTab: 'transcript', toTab: 'timeline'})
    );

    await userEvent.click(screen.getByRole('tab', {name: 'Transcript'}));
    expect(trackAnalytics).toHaveBeenCalledWith(
      'conversations.detail.tab-switch',
      expect.objectContaining({fromTab: 'timeline', toTab: 'transcript'})
    );
  });

  it('selects messages on their own tab and clears the selection on close', async () => {
    const {router} = renderPage();

    await userEvent.click(await screen.findByRole('button', {name: 'First answer'}));
    expect(await screen.findByRole('tab', {name: 'Output'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    expect(router.location.query).toMatchObject({
      spanId: 'span-a',
      message: 'assistant',
      detailTab: 'output',
    });
    expect(screen.getByRole('button', {pressed: true})).toHaveTextContent('First answer');

    await userEvent.click(screen.getByRole('button', {name: 'First?'}));
    await waitFor(() =>
      expect(screen.getByRole('tab', {name: 'Input'})).toHaveAttribute(
        'aria-selected',
        'true'
      )
    );
    expect(router.location.query).toMatchObject({spanId: 'span-a', message: 'user'});
    expect(screen.getByRole('button', {pressed: true})).toHaveTextContent('First?');

    await userEvent.click(screen.getByRole('button', {name: 'Close'}));
    await waitFor(() => expect(router.location.query.spanId).toBeUndefined());
    expect(router.location.query.message).toBeUndefined();
  });

  it('keeps the selected message across views until another span is selected', async () => {
    const {router} = renderPage([], {
      spanId: 'span-a',
      message: 'user',
      tab: 'transcript',
    });
    expect(await screen.findByRole('button', {pressed: true})).toHaveTextContent(
      'First?'
    );

    await userEvent.click(screen.getByRole('tab', {name: 'Timeline'}));
    expect(await screen.findByText('ID: span-a')).toBeInTheDocument();
    expect(router.location.query).toMatchObject({spanId: 'span-a', message: 'user'});

    await userEvent.click(screen.getByRole('button', {name: /second turn/}));
    expect(await screen.findByText('ID: span-b')).toBeInTheDocument();
    expect(router.location.query.spanId).toBe('span-b');
    expect(router.location.query.message).toBeUndefined();

    await userEvent.click(screen.getByRole('tab', {name: 'Transcript'}));
    expect(await screen.findByRole('button', {pressed: true})).toHaveTextContent(
      'Second answer'
    );
  });

  it('shows the export and expand all buttons only on the transcript tab', async () => {
    renderPage();

    // The transcript tab exposes the export control once messages have loaded.
    expect(
      await screen.findByRole('button', {name: 'Export transcript'})
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Expand all'})).toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', {name: 'Timeline'}));

    // The timeline tab has no transcript to export or expand.
    expect(
      screen.queryByRole('button', {name: 'Export transcript'})
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Expand all'})).not.toBeInTheDocument();
  });

  it('downloads the full conversation transcript as a markdown file', async () => {
    const blobs: Blob[] = [];
    const createObjectURL = jest.fn((blob: Blob) => {
      blobs.push(blob);
      return 'blob:conversation';
    });
    window.URL.createObjectURL = createObjectURL;
    window.URL.revokeObjectURL = jest.fn();
    const clickSpy = jest
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => {});

    renderPage();

    await userEvent.click(await screen.findByRole('button', {name: 'Export transcript'}));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Download .md'}));

    await waitFor(() => expect(createObjectURL).toHaveBeenCalled());
    expect(clickSpy).toHaveBeenCalled();

    const markdown = await blobs[0]!.text();
    expect(markdown).toContain('First answer');
    expect(markdown).toContain('Second answer');

    clickSpy.mockRestore();
  });

  it('copies the full conversation transcript to the clipboard', async () => {
    const writeText = jest.fn().mockResolvedValue(undefined);
    Object.assign(navigator, {clipboard: {writeText}});

    renderPage();

    await userEvent.click(await screen.findByRole('button', {name: 'Export transcript'}));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Copy to clipboard'}));

    await waitFor(() => expect(writeText).toHaveBeenCalled());
    const copied = writeText.mock.calls[0]![0] as string;
    expect(copied).toContain('First answer');
    expect(copied).toContain('Second answer');
  });
});

// The SDK recorded the LLM calls but not their messages.
const UNCAPTURED_CONVERSATION_BODY = [
  spanFixture({
    span_id: 'span-a',
    'span.name': 'classify email',
    'precise.start_ts': 1000,
    'precise.finish_ts': 1000.5,
    'gen_ai.usage.input_tokens': 120,
  }),
];

describe('ConversationDetailPage default tab', () => {
  beforeEach(() => {
    Element.prototype.scrollTo = jest.fn();
    Element.prototype.scrollIntoView = jest.fn();
    MockApiClient.clearMockResponses();
    act(() => {
      PageFiltersStore.reset();
      PageFiltersStore.init();
    });
  });

  it('opens the transcript when messages were captured', async () => {
    mockApis();
    renderPage();

    expect(await screen.findByText('First answer')).toBeInTheDocument();
    expect(screen.getByRole('tab', {name: 'Transcript'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
  });

  it('opens the timeline when no messages were captured', async () => {
    mockApis(null, UNCAPTURED_CONVERSATION_BODY);
    renderPage();

    // No tab is shown while the first page decides the default
    expect(screen.queryByRole('tab', {name: 'Transcript'})).not.toBeInTheDocument();

    await waitFor(() =>
      expect(screen.getByRole('tab', {name: 'Timeline'})).toHaveAttribute(
        'aria-selected',
        'true'
      )
    );
    expect(screen.queryByText('<not reported>')).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Export transcript'})
    ).not.toBeInTheDocument();
  });

  it('keeps an explicit transcript tab when no messages were captured', async () => {
    mockApis(null, UNCAPTURED_CONVERSATION_BODY);
    renderPage([], {tab: 'transcript'});

    expect((await screen.findAllByText('<not reported>')).length).toBeGreaterThan(0);
    expect(screen.getByRole('tab', {name: 'Transcript'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
  });

  it('tracks leaving the default timeline tab', async () => {
    mockApis(null, UNCAPTURED_CONVERSATION_BODY);
    renderPage();

    await waitFor(() =>
      expect(screen.getByRole('tab', {name: 'Timeline'})).toHaveAttribute(
        'aria-selected',
        'true'
      )
    );
    await userEvent.click(screen.getByRole('tab', {name: 'Transcript'}));

    expect(trackAnalytics).toHaveBeenCalledWith(
      'conversations.detail.tab-switch',
      expect.objectContaining({fromTab: 'timeline', toTab: 'transcript'})
    );
    expect((await screen.findAllByText('<not reported>')).length).toBeGreaterThan(0);
  });
});

describe('ConversationDetailPage breadcrumbs', () => {
  beforeEach(() => {
    // jsdom implements neither scroll API the view relies on.
    Element.prototype.scrollTo = jest.fn();
    Element.prototype.scrollIntoView = jest.fn();
    MockApiClient.clearMockResponses();
    act(() => {
      PageFiltersStore.reset();
      PageFiltersStore.init();
    });
    mockApis();
  });

  it('renders the parent link, conversation id heading, and copy action', async () => {
    renderPage();

    // The page renders outside a <main> here, so the EntityHeader's <header>
    // is a banner too; the TopBar is the one holding the breadcrumbs.
    const topBar = await waitFor(() => {
      const banner = screen
        .getAllByRole('banner')
        .find(element =>
          within(element).queryByRole('button', {name: 'Copy conversation ID'})
        );
      expect(banner).toBeDefined();
      return banner!;
    });

    expect(
      await within(topBar).findByRole('link', {name: CONVERSATIONS_SIDEBAR_LABEL})
    ).toBeInTheDocument();
    // The conversation id is the top-bar identifier, owned by the TopBar title
    // slot, alongside the copy affordance.
    expect(
      within(topBar).getByRole('heading', {name: new RegExp(CONVERSATION_ID)})
    ).toBeInTheDocument();
    expect(
      within(topBar).getByRole('button', {name: 'Copy conversation ID'})
    ).toBeInTheDocument();
  });
});

describe('ConversationDetailPage title', () => {
  beforeEach(() => {
    Element.prototype.scrollTo = jest.fn();
    MockApiClient.clearMockResponses();
    act(() => {
      PageFiltersStore.reset();
      PageFiltersStore.init();
    });
  });

  it('shows the conversation title as the heading when present', async () => {
    mockApis('Trip planning assistant');
    renderPage();

    expect(
      await screen.findByRole('heading', {name: 'Conversation, Trip planning assistant'})
    ).toBeInTheDocument();
  });

  it('calls a conversation without a title untitled', async () => {
    mockApis();
    renderPage();

    expect(
      await screen.findByRole('heading', {name: 'Conversation, Untitled conversation'})
    ).toBeInTheDocument();
  });
});

/**
 * The stats row item labelled `label`, once the header has loaded.
 */
function findStat(label: string) {
  return waitFor(() => {
    const list = screen.getByRole('list', {name: 'Conversation stats'});
    const stat = within(list)
      .getAllByRole('listitem')
      .find(item => within(item).queryByText(label));
    expect(stat).toBeDefined();
    return stat!;
  });
}

describe('ConversationDetailPage summary stats', () => {
  beforeEach(() => {
    Element.prototype.scrollTo = jest.fn();
    Element.prototype.scrollIntoView = jest.fn();
    MockApiClient.clearMockResponses();
    act(() => {
      PageFiltersStore.reset();
      PageFiltersStore.init();
    });
  });

  it('uses token counters from the API without reconciling them', async () => {
    mockApis(null, CONVERSATION_BODY, {
      usageByModel: [
        {
          cacheReadTokens: 80,
          cacheWriteTokens: 0,
          inputCost: 0,
          inputTokens: 100,
          llmCalls: 1,
          model: null,
          outputCost: 0,
          outputTokens: 20,
          reasoningTokens: 0,
          totalCost: 0,
          totalTokens: 200,
        },
      ],
      totalTokens: 200,
    });
    renderPage();

    const tokenCount = within(await findStat('Tokens')).getByText('200');
    await userEvent.hover(tokenCount);

    expect(await screen.findAllByText('200')).toHaveLength(2);
    expect(screen.getByText('100')).toBeInTheDocument();
    expect(screen.getByText('Unknown model')).toBeInTheDocument();
    expect(screen.queryByText('Input cost')).not.toBeInTheDocument();
  });

  it('uses the API token breakdown ordered by model usage', async () => {
    mockApis(null, CONVERSATION_BODY, {
      usageByModel: [
        {
          cacheReadTokens: 20,
          cacheWriteTokens: 10,
          inputCost: 0.02,
          inputTokens: 200,
          llmCalls: 1,
          model: 'model-beta',
          outputCost: 0.01,
          outputTokens: 100,
          reasoningTokens: 30,
          totalCost: 0.03,
          totalTokens: 300,
        },
        {
          cacheReadTokens: 10,
          cacheWriteTokens: 5,
          inputCost: 0.015,
          inputTokens: 180,
          llmCalls: 1,
          model: 'model-alpha',
          outputCost: 0.01,
          outputTokens: 70,
          reasoningTokens: 20,
          totalCost: 0.025,
          totalTokens: 250,
        },
      ],
      totalCost: 0.055,
      totalTokens: 550,
    });
    renderPage();

    const tokenCount = within(await findStat('Tokens')).getByText('550');
    expect(tokenCount).not.toHaveAttribute('title');
    await userEvent.hover(tokenCount);

    const modelAlpha = await screen.findByText('model-alpha');
    expect(screen.getAllByText('model-alpha')).toHaveLength(1);
    const modelBeta = screen.getByText('model-beta');
    expect(modelBeta.compareDocumentPosition(modelAlpha)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING
    );
  });

  it('orders API call and cost breakdowns by their metric', async () => {
    mockApis(null, CONVERSATION_BODY, {
      llmCalls: 3,
      usageByModel: [
        {
          cacheReadTokens: 0,
          cacheWriteTokens: 0,
          inputCost: 0.02,
          inputTokens: 70,
          llmCalls: 2,
          model: 'model-alpha',
          outputCost: 0.01,
          outputTokens: 30,
          reasoningTokens: 0,
          totalCost: 0.03,
          totalTokens: 100,
        },
        {
          cacheReadTokens: 0,
          cacheWriteTokens: 0,
          inputCost: 0.03,
          inputTokens: 50,
          llmCalls: 1,
          model: 'model-beta',
          outputCost: 0.01,
          outputTokens: 20,
          reasoningTokens: 0,
          totalCost: 0.04,
          totalTokens: 70,
        },
      ],
      totalCost: 0.07,
    });
    renderPage();

    const llmCalls = within(await findStat('LLM Calls')).getByText('3');
    expect(llmCalls).not.toHaveAttribute('title');
    await userEvent.hover(llmCalls);

    const callsAlpha = await screen.findByText('model-alpha');
    const callsBeta = screen.getByText('model-beta');
    expect(callsAlpha.compareDocumentPosition(callsBeta)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING
    );
    expect(
      within(callsAlpha.parentElement!.parentElement!.parentElement!).getByText('2')
    ).toBeInTheDocument();
    expect(
      within(callsBeta.parentElement!.parentElement!.parentElement!).getByText('1')
    ).toBeInTheDocument();

    await userEvent.unhover(llmCalls);
    await waitForElementToBeRemoved(callsAlpha);

    const cost = within(await findStat('Cost')).getByText('$0.07');
    expect(cost).not.toHaveAttribute('title');
    await userEvent.hover(cost);

    const costBeta = await screen.findByText('model-beta');
    const costAlpha = screen.getByText('model-alpha');
    expect(costBeta.compareDocumentPosition(costAlpha)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING
    );
    expect(screen.getAllByText('Input cost')).toHaveLength(2);
    expect(screen.getAllByText('Output cost')).toHaveLength(2);
    expect(screen.queryByText('Input')).not.toBeInTheDocument();
  });

  it('preserves the no-cost explanation when no cost is recorded', async () => {
    mockApis();
    renderPage();

    const costStat = await findStat('Cost');
    // An empty value is read "No data" in place of its dash.
    await userEvent.hover(within(costStat).getByText('No data'));

    expect(await screen.findByText(/No cost recorded/)).toBeInTheDocument();
  });

  it('explains a negative cost', async () => {
    mockApis(null, CONVERSATION_BODY, {totalCost: -0.5});
    renderPage();

    await userEvent.hover(within(await findStat('Cost')).getByText('$-0.5'));

    expect(
      await screen.findByText(/Negative costs indicate an error/)
    ).toBeInTheDocument();
  });

  it('does not show empty metric breakdown tooltips', async () => {
    mockApis(null, CONVERSATION_BODY, {llmCalls: 0});
    renderPage();

    const llmCalls = within(await findStat('LLM Calls')).getByText('0');
    await userEvent.hover(llmCalls);
    expect(screen.queryByRole('dialog', {name: 'Model metrics'})).not.toBeInTheDocument();
    await userEvent.unhover(llmCalls);

    await userEvent.hover(within(await findStat('Tokens')).getByText('0'));
    expect(
      screen.queryByRole('dialog', {name: 'Token breakdown'})
    ).not.toBeInTheDocument();
  });

  it('orders the stats', async () => {
    mockApis();
    renderPage();

    await findStat('Errors');
    const list = screen.getByRole('list', {name: 'Conversation stats'});
    const items = within(list).getAllByRole('listitem');
    expect(items).toHaveLength(5);
    ['LLM Calls', 'Tokens', 'Cost', 'Traces', 'Errors'].forEach((label, index) =>
      expect(items[index]).toHaveTextContent(new RegExp(`^${label}`))
    );
  });

  it('uses conversation-wide errors even when loaded spans have no errors', async () => {
    mockApis(null, CONVERSATION_BODY, {errors: 7});
    renderPage();

    const errorsLink = within(await findStat('Errors')).getByRole('link', {name: '7'});
    const url = new URL(errorsLink.getAttribute('href')!, 'https://sentry.io');
    expect(url.searchParams.get('query')).toBe(
      `gen_ai.conversation.id:"${CONVERSATION_ID}" has:span.status !span.status:[ok,cancelled,unknown]`
    );
  });

  it('lists errored tools first whatever order the API returns', async () => {
    mockApis(null, CONVERSATION_BODY, {
      errors: 1,
      errorToolNames: ['zeta_tool'],
      toolNames: ['alpha_tool', 'zeta_tool'],
    });
    renderPage();

    const tools = await screen.findByRole('list', {name: 'Tools'});
    const names = within(tools)
      .getAllByText(/^(alpha|zeta)_tool$/)
      .map(tool => tool.textContent);
    // Alphabetically alpha_tool would lead, but the errored zeta_tool outranks it.
    expect(names).toEqual(['zeta_tool', 'alpha_tool']);
  });

  it('shows four tools and reveals the rest on demand', async () => {
    mockApis(null, CONVERSATION_BODY, {
      toolNames: ['tool_a', 'tool_b', 'tool_c', 'tool_d', 'tool_e', 'tool_f'],
    });
    renderPage();

    const tools = await screen.findByRole('list', {name: 'Tools'});
    expect(within(tools).getAllByText(/^tool_/)).toHaveLength(4);
    expect(within(tools).queryByText('tool_e')).not.toBeInTheDocument();

    await userEvent.click(within(tools).getByRole('button', {name: '+2 more'}));

    expect(within(tools).getAllByText(/^tool_/)).toHaveLength(6);
    expect(within(tools).getByText('tool_f')).toBeInTheDocument();
  });

  it('shows the classifiers that the conversation matches', async () => {
    const classifier = {
      classifierId: '1',
      name: 'User frustration',
      resultAttribute: 'user_frustration',
      outputType: 'binary' as const,
      label: 'true',
    };
    mockApis(null, CONVERSATION_BODY, undefined, {
      classifiers: [
        classifier,
        {...classifier, classifierId: '2', name: 'Agent refused', label: 'false'},
      ],
    });
    renderPage();

    const classifiers = await screen.findByRole('list', {name: 'Classifiers'});
    expect(within(classifiers).getByText('User frustration')).toBeInTheDocument();
    expect(screen.queryByText('Agent refused')).not.toBeInTheDocument();
  });

  it('shows the user when the spans carry one', async () => {
    mockApis(null, [
      spanFixture({...CONVERSATION_BODY[0], 'user.email': 'user@example.com'}),
    ]);
    renderPage();

    const details = await screen.findByRole('list', {name: 'Conversation details'});
    // Named for the field by its hidden label, then again by its tooltip.
    expect(await within(details).findByText('User email')).toBeInTheDocument();
    await userEvent.hover(within(details).getByText('user@example.com'));
    expect(await screen.findAllByText('User email')).toHaveLength(2);
  });

  it('names the user ID as the source when it is all the spans carry', async () => {
    mockApis(null, [spanFixture({...CONVERSATION_BODY[0], 'user.id': '12345'})]);
    renderPage();

    const details = await screen.findByRole('list', {name: 'Conversation details'});
    expect(await within(details).findByText('User ID')).toBeInTheDocument();
    await userEvent.hover(within(details).getByText('12345'));
    expect(await screen.findAllByText('User ID')).toHaveLength(2);
  });

  it('explains a user every field of which was scrubbed', async () => {
    mockApis(null, [
      spanFixture({
        ...CONVERSATION_BODY[0],
        'user.email': '[Filtered]',
        meta: {
          'user.email': {meta: {value: {'': {len: 16, rem: [['strip-fields', 's']]}}}},
        },
      }),
    ]);
    renderPage();

    const details = await screen.findByRole('list', {name: 'Conversation details'});
    await userEvent.hover(await within(details).findByText('[Filtered]'));
    expect(
      await screen.findByText('User email replaced by data scrubbing.')
    ).toBeInTheDocument();
  });

  it('leaves out the user when the spans carry none', async () => {
    mockApis();
    renderPage();

    const details = await screen.findByRole('list', {name: 'Conversation details'});
    await within(details).findByText('Jan 1, 1970 12:16:40 AM UTC');
    expect(within(details).queryByText(/^User /)).not.toBeInTheDocument();
  });

  it('links a single trace straight to the trace view', async () => {
    mockApis();
    renderPage();

    const tracesLink = within(await findStat('Traces')).getByRole('link', {name: '1'});
    expect(tracesLink).toHaveAttribute(
      'href',
      expect.stringContaining('/explore/traces/trace/trace-1/?node=span-span-a')
    );
  });

  it('links several traces to every trace in the conversation', async () => {
    mockApis(null, [
      CONVERSATION_BODY[0]!,
      spanFixture({...CONVERSATION_BODY[1], trace: 'trace-2'}),
    ]);
    renderPage();

    const tracesLink = within(await findStat('Traces')).getByRole('link', {name: '2'});
    const url = new URL(tracesLink.getAttribute('href')!, 'https://sentry.io');
    expect(url.searchParams.get('query')).toBe(
      `gen_ai.conversation.id:"${CONVERSATION_ID}"`
    );
  });

  it('marks the trace count as partial while more spans are to load', async () => {
    mockApis(null, CONVERSATION_BODY, {}, {nextCursor: 'next'});
    renderPage();

    const tracesLink = within(await findStat('Traces')).getByRole('link', {name: '1+'});
    const url = new URL(tracesLink.getAttribute('href')!, 'https://sentry.io');
    expect(url.searchParams.get('query')).toBe(
      `gen_ai.conversation.id:"${CONVERSATION_ID}"`
    );
  });

  it('shows no traces without a link', async () => {
    mockApis(null, []);
    renderPage();

    const tracesStat = await findStat('Traces');
    expect(within(tracesStat).getByText('0')).toBeInTheDocument();
    expect(within(tracesStat).queryByRole('link')).not.toBeInTheDocument();
  });
});

describe('ConversationDetailPage time window', () => {
  beforeEach(() => {
    Element.prototype.scrollTo = jest.fn();
    Element.prototype.scrollIntoView = jest.fn();
    MockApiClient.clearMockResponses();
    act(() => {
      PageFiltersStore.reset();
      PageFiltersStore.init();
    });
    mockApis();
  });

  it('queries the URL time window even when the page filters have not caught up', async () => {
    // The page filters still hold the list page's selection, as they do right
    // after navigating from the list.
    act(() =>
      PageFiltersStore.onInitializeUrlState({
        projects: [],
        environments: [],
        datetime: {start: null, end: null, period: '7d', utc: null},
      })
    );
    const conversationRequest = MockApiClient.addMockResponse({
      url: `/organizations/org-slug/agents/conversations/${CONVERSATION_ID}/`,
      body: {conversationId: CONVERSATION_ID, title: null, spans: CONVERSATION_BODY},
    });

    renderPage([], {start: '2026-09-24T08:06:04.000Z', end: '2026-09-25T10:29:16.000Z'});

    await waitFor(() => expect(conversationRequest).toHaveBeenCalled());
    for (const [, options] of conversationRequest.mock.calls) {
      expect(options.query).toEqual(
        expect.objectContaining({
          start: '2026-09-24T07:06:04.000Z',
          end: '2026-09-25T11:29:16.000Z',
        })
      );
      expect(options.query).not.toHaveProperty('statsPeriod');
    }
  });

  it('reads URL times without an offset as UTC', async () => {
    // The page filters write start/end without an offset. Read in a timezone
    // behind UTC, they must not shift the queried window.
    const originalTimezone = process.env.TZ;
    process.env.TZ = 'America/Los_Angeles';
    try {
      const conversationRequest = MockApiClient.addMockResponse({
        url: `/organizations/org-slug/agents/conversations/${CONVERSATION_ID}/`,
        body: {conversationId: CONVERSATION_ID, title: null, spans: CONVERSATION_BODY},
      });

      renderPage([], {start: '2026-09-24T08:06:04', end: '2026-09-25T10:29:16'});

      await waitFor(() => expect(conversationRequest).toHaveBeenCalled());
      for (const [, options] of conversationRequest.mock.calls) {
        expect(options.query).toEqual(
          expect.objectContaining({
            start: '2026-09-24T07:06:04.000Z',
            end: '2026-09-25T11:29:16.000Z',
          })
        );
      }
    } finally {
      process.env.TZ = originalTimezone;
    }
  });
});

describe('ConversationDetailPage sub-conversations', () => {
  const LIST_URL = '/organizations/org-slug/agents/conversations/';
  const TREE = `root~${CONVERSATION_ID}`;
  const CHILD = ConversationFixture({
    conversationId: 'child-1',
    flow: ['researcher'],
    firstInput: 'Find sources',
    // Between the two turns, so it joins the second one.
    startTimestamp: 1_500_000,
    endTimestamp: 1_600_000,
  });

  function mockSubConversations(
    body: unknown[] = [CHILD],
    {hasMore = false}: {hasMore?: boolean} = {}
  ) {
    return MockApiClient.addMockResponse({
      url: LIST_URL,
      body,
      headers: hasMore
        ? {
            Link: `<${LIST_URL}?cursor=0:100:0>; rel="next"; results="true"; cursor="0:100:0"`,
          }
        : undefined,
    });
  }

  function getTopBar() {
    return waitFor(() => {
      const banner = screen
        .getAllByRole('banner')
        .find(element =>
          within(element).queryByRole('button', {name: 'Copy conversation ID'})
        );
      expect(banner).toBeDefined();
      return banner!;
    });
  }

  beforeEach(() => {
    Element.prototype.scrollTo = jest.fn();
    Element.prototype.scrollIntoView = jest.fn();
    MockApiClient.clearMockResponses();
    jest.mocked(trackAnalytics).mockClear();
    act(() => {
      PageFiltersStore.reset();
      PageFiltersStore.init();
    });
  });

  it('does not look them up for a conversation without a tree', async () => {
    mockApis();
    const listRequest = mockSubConversations();
    renderPage();

    expect(await screen.findByText('Second answer')).toBeInTheDocument();
    expect(listRequest).not.toHaveBeenCalled();
    expect(trackAnalytics).not.toHaveBeenCalledWith(
      'conversations.detail.tree-view',
      expect.anything()
    );
  });

  it('shows the direct sub-conversations in the transcript', async () => {
    mockApis(null, CONVERSATION_BODY, {}, {conversationTree: TREE});
    const listRequest = mockSubConversations();
    renderPage();

    expect(await screen.findByText('researcher')).toBeInTheDocument();
    expect(listRequest).toHaveBeenCalledTimes(1);
    expect(listRequest.mock.calls[0][1].query).toEqual(
      expect.objectContaining({
        query: `gen_ai.conversation.tree:"${TREE}~*" !gen_ai.conversation.tree:"${TREE}~*~*"`,
        project: [1],
        per_page: 100,
        sort: ['conversation.conversationId'],
      })
    );
    await waitFor(() =>
      expect(trackAnalytics).toHaveBeenCalledWith(
        'conversations.detail.tree-view',
        expect.objectContaining({depth: 1, child_count: 1, has_more_children: false})
      )
    );
    expect(
      screen.queryByRole('button', {name: 'All sub-conversations'})
    ).not.toBeInTheDocument();
  });

  it('waits for the turn a sub-conversation joins while more spans are loading', async () => {
    const [firstTurn, secondTurn] = CONVERSATION_BODY;
    // The page ends in a turn without a reply. Its tool calls, and the sub-conversation
    // they started, move to the second turn when that loads.
    const firstPage = [
      firstTurn!,
      spanFixture({
        span_id: 'span-tool',
        'span.name': 'task',
        'precise.start_ts': 1500,
        'precise.finish_ts': 1600,
        'gen_ai.operation.type': 'tool',
        'gen_ai.tool.name': 'task',
      }),
      spanFixture({
        span_id: 'span-tools-only',
        'span.name': 'tools only turn',
        'precise.start_ts': 1601,
        'precise.finish_ts': 1602,
        'gen_ai.input.messages': JSON.stringify([{role: 'user', content: 'Go on'}]),
      }),
    ];
    mockApis(null, firstPage, {}, {conversationTree: TREE, nextCursor: 'next'});
    mockApis(null, [secondTurn!], {}, {conversationTree: TREE, cursor: 'next'});
    mockSubConversations();
    renderPage();

    expect(await screen.findByText('First answer')).toBeInTheDocument();
    await waitFor(() =>
      expect(trackAnalytics).toHaveBeenCalledWith(
        'conversations.detail.tree-view',
        expect.objectContaining({child_count: 1})
      )
    );
    expect(screen.queryByText('researcher')).not.toBeInTheDocument();

    await userEvent.click(await screen.findByRole('button', {name: 'Jump to end'}));

    expect(await screen.findByText('researcher')).toBeInTheDocument();
  });

  it('links to the conversations above it', async () => {
    mockApis(
      null,
      CONVERSATION_BODY,
      {},
      {conversationTree: `top~middle~${CONVERSATION_ID}`}
    );
    mockSubConversations([]);
    renderPage();

    const topBar = await getTopBar();
    const parent = await within(topBar).findByRole('link', {name: 'Conversation middle'});
    expect(parent).toHaveAttribute(
      'href',
      expect.stringContaining('/explore/agents/conversations/middle/?')
    );
    expect(parent).toHaveAttribute(
      'href',
      expect.stringContaining('referrer=conversation-tree-ancestor')
    );
    expect(
      within(topBar).getByRole('link', {name: 'Conversation top'})
    ).toBeInTheDocument();
  });

  it('links to all sub-conversations when there are more than it shows', async () => {
    mockApis(null, CONVERSATION_BODY, {}, {conversationTree: TREE});
    mockSubConversations([CHILD], {hasMore: true});
    renderPage();

    const allLink = await screen.findByRole('button', {name: 'All sub-conversations'});
    const href = allLink.getAttribute('href') ?? '';
    expect(href).toContain('/explore/agents/?');
    expect(new URL(href, 'https://sentry.io').searchParams.get('query')).toBe(
      `gen_ai.conversation.tree:"${TREE}~*" !gen_ai.conversation.tree:"${TREE}~*~*"`
    );
    await waitFor(() =>
      expect(trackAnalytics).toHaveBeenCalledWith(
        'conversations.detail.tree-view',
        expect.objectContaining({has_more_children: true})
      )
    );
  });

  it('offers a retry when they fail to load', async () => {
    mockApis(null, CONVERSATION_BODY, {}, {conversationTree: TREE});
    MockApiClient.addMockResponse({url: LIST_URL, statusCode: 500, body: {}});
    renderPage();

    expect(
      await screen.findByText('Failed to load sub-conversations.')
    ).toBeInTheDocument();
    expect(trackAnalytics).not.toHaveBeenCalledWith(
      'conversations.detail.tree-view',
      expect.anything()
    );

    mockSubConversations();
    await userEvent.click(screen.getByRole('button', {name: 'Retry'}));

    expect(await screen.findByText('researcher')).toBeInTheDocument();
    expect(
      screen.queryByText('Failed to load sub-conversations.')
    ).not.toBeInTheDocument();
    expect(trackAnalytics).toHaveBeenCalledWith(
      'conversations.detail.tree-view',
      expect.objectContaining({child_count: 1})
    );
  });
});
