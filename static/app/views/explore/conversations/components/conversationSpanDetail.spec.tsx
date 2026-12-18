import {DashboardFixture} from 'sentry-fixture/dashboard';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {act, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {hasAnnotations} from '@sentry/scraps/markdown/annotation';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import {PrebuiltDashboardId} from 'sentry/views/dashboards/utils/prebuiltDashboardId';
import {EapSpanNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/eapSpanNode';
import {makeEAPSpan} from 'sentry/views/performance/traceDetails/traceModels/traceTreeTestUtils';

import {ConversationSpanDetail} from './conversationSpanDetail';

const organization = OrganizationFixture();
const project = ProjectFixture({id: '1'});

function makeNode(
  eventId: string,
  operationName: string,
  attributes: Record<string, string> = {}
) {
  return new EapSpanNode(
    null,
    makeEAPSpan({
      event_id: eventId,
      project_id: 1,
      project_slug: project.slug,
      op: `gen_ai.${operationName}`,
      additional_attributes: {'gen_ai.operation.name': operationName, ...attributes},
    }),
    {organization}
  );
}

function mockAttributes(eventId: string, attributes: Array<Record<string, string>>) {
  MockApiClient.addMockResponse({
    url: `/projects/${organization.slug}/${project.slug}/trace-items/${eventId}/`,
    body: {itemId: eventId, timestamp: '2020-01-01T00:00:00Z', meta: {}, attributes},
  });
}

function mockDecisionAttributes() {
  mockAttributes('decision-span', [
    {name: 'gen_ai.operation.name', type: 'str', value: 'decide'},
    {
      name: 'gen_ai.input.messages',
      type: 'str',
      value: JSON.stringify([
        {
          type: 'evaluation',
          state: 'I cannot log in.',
          questions: {authIssue: {type: 'boolean'}},
        },
      ]),
    },
    {
      name: 'gen_ai.output.messages',
      type: 'str',
      value: JSON.stringify([
        {type: 'evaluation', answers: {authIssue: {type: 'boolean', probability: 0.9}}},
      ]),
    },
  ]);
}

function mockExtractionAttributes() {
  mockAttributes('extraction-span', [
    {name: 'gen_ai.operation.name', type: 'str', value: 'extract'},
    {
      name: 'gen_ai.input.messages',
      type: 'str',
      value: JSON.stringify([
        {state: 'Invoice INV-2291', fields: {invoice_number: {type: 'text'}}},
      ]),
    },
    {
      name: 'gen_ai.output.messages',
      type: 'str',
      value: JSON.stringify([
        {answers: {invoice_number: {type: 'text', span: [8, 16], value: 'INV-2291'}}},
      ]),
    },
  ]);
}

describe('ConversationSpanDetail', () => {
  beforeEach(() => {
    Element.prototype.scrollTo = jest.fn();
    MockApiClient.clearMockResponses();
    act(() => ProjectsStore.loadInitialData([project]));
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/dashboards/`,
      body: [
        DashboardFixture([], {
          id: '100',
          prebuiltId: PrebuiltDashboardId.AI_AGENTS_MODELS,
        }),
        DashboardFixture([], {
          id: '200',
          prebuiltId: PrebuiltDashboardId.AI_AGENTS_TOOLS,
        }),
      ],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: []},
    });
  });

  it.each([
    ['gen_ai.response.model', 'gpt-4o', 'chat', 'View model dashboard', '100'],
    ['gen_ai.tool.name', 'lookup', 'execute_tool', 'View tool dashboard', '200'],
  ] as const)(
    'shows a dashboard button after %s',
    async (field, value, operation, label, id) => {
      mockAttributes('ai-span', [
        {
          name: 'gen_ai.operation.type',
          type: 'str',
          value: operation === 'chat' ? 'ai_client' : 'tool',
        },
        {name: field, type: 'str', value},
      ]);
      render(
        <ConversationSpanDetail
          node={makeNode('ai-span', operation)}
          traceId="trace-id"
          activeTab="input"
          onTabChange={jest.fn()}
        />,
        {
          organization,
          initialRouterConfig: {
            location: {
              pathname: '/',
              query: {
                project: ['1', '2'],
                environment: 'production',
                start: '2026-06-01T00:00:00',
                end: '2026-06-01T00:00:05',
                utc: 'true',
              },
            },
          },
        }
      );

      const dashboardButton = await screen.findByRole('button', {name: label});
      const url = new URL(dashboardButton.getAttribute('href')!, 'https://sentry.io');
      expect(url.pathname).toBe(`/organizations/${organization.slug}/dashboard/${id}/`);
      expect(url.searchParams.getAll('project')).toEqual(['1', '2']);
      expect(url.searchParams.get('environment')).toBe('production');
      expect(url.searchParams.has('statsPeriod')).toBe(false);
      expect(url.searchParams.has('start')).toBe(false);
      expect(url.searchParams.has('end')).toBe(false);
      expect(url.searchParams.has('utc')).toBe(false);
      expect(JSON.parse(url.searchParams.get('globalFilter')!).value).toBe(
        `${field}:[${value}]`
      );
      expect(screen.getByText(value)).toAppearBefore(dashboardButton);
    }
  );

  it.each([
    [
      'a failed tool call',
      'tool',
      [
        {name: 'span.status', type: 'str', value: 'error'},
        {name: 'error.type', type: 'str', value: 'RateLimitError'},
        {name: 'span.status.message', type: 'str', value: 'Rate limit exceeded'},
      ],
      ['RateLimitError', 'Rate limit exceeded'],
    ],
    [
      'a failed tool call without a message',
      'tool',
      [{name: 'span.status', type: 'str', value: 'error'}],
      ['Tool Error', 'This tool call failed but has no associated issue.'],
    ],
    [
      'an MCP tool result flagged as an error',
      'tool',
      [
        {name: 'span.status', type: 'str', value: 'ok'},
        {name: 'mcp.tool.result.is_error', type: 'str', value: 'true'},
        {name: 'mcp.tool.result.content', type: 'str', value: 'File not found'},
      ],
      ['Tool Error', 'File not found'],
    ],
    [
      'a successful tool call',
      'tool',
      [{name: 'span.status', type: 'str', value: 'ok'}],
      null,
    ],
    [
      'a failed span that is not a tool call',
      'ai_client',
      [
        {name: 'span.status', type: 'str', value: 'error'},
        {name: 'span.status.message', type: 'str', value: 'Context window exceeded'},
      ],
      ['Error', 'Context window exceeded'],
    ],
    [
      'a failed span that is not a tool call and has no message',
      'ai_client',
      [{name: 'span.status', type: 'str', value: 'error'}],
      null,
    ],
  ] as const)('shows the error of %s', async (_, operationType, attributes, expected) => {
    mockAttributes('span', [...attributes]);
    render(
      <ConversationSpanDetail
        node={makeNode('span', operationType, {'gen_ai.operation.type': operationType})}
        traceId="trace-id"
        activeTab="input"
        onTabChange={jest.fn()}
      />,
      {organization}
    );

    await screen.findByRole('tab', {name: 'Input'});
    if (expected) {
      for (const text of expected) {
        expect(await screen.findByText(text)).toBeInTheDocument();
      }
    } else {
      expect(screen.queryByText('Tool Error')).not.toBeInTheDocument();
      expect(screen.queryByText('Error')).not.toBeInTheDocument();
      expect(
        screen.queryByText('This tool call failed but has no associated issue.')
      ).not.toBeInTheDocument();
    }
  });

  describe('scrubbed values', () => {
    const toolArguments = JSON.stringify({to: '[email]', subject: 'Hello'});
    const toolResult = 'Sent to [email]';

    function remark(value: string) {
      const start = value.indexOf('[email]');
      return {
        meta: {
          value: {
            '': {rem: [['@email:replace', 's', start, start + '[email]'.length]], len: 0},
          },
        },
      };
    }

    function renderToolSpan(activeTab: 'input' | 'output') {
      MockApiClient.addMockResponse({
        url: `/projects/${organization.slug}/${project.slug}/trace-items/tool-span/`,
        body: {
          itemId: 'tool-span',
          timestamp: '2020-01-01T00:00:00Z',
          attributes: [
            {name: 'gen_ai.operation.type', type: 'str', value: 'tool'},
            {name: 'gen_ai.tool.call.arguments', type: 'str', value: toolArguments},
            {name: 'gen_ai.tool.call.result', type: 'str', value: toolResult},
          ],
          meta: {
            'gen_ai.tool.call.arguments': remark(toolArguments),
            'gen_ai.tool.call.result': remark(toolResult),
          },
        },
      });
      return render(
        <ConversationSpanDetail
          node={makeNode('tool-span', 'execute_tool')}
          traceId="trace-id"
          activeTab={activeTab}
          onTabChange={jest.fn()}
        />,
        {organization}
      );
    }

    it('marks the scrubbed values of the input', async () => {
      const {container} = renderToolSpan('input');

      expect(await screen.findByText('[email]')).toBeInTheDocument();
      expect(container).toHaveTextContent('subject: "Hello"');
      expect(hasAnnotations(container.textContent ?? '')).toBe(false);
    });

    it('explains the scrubbed values of the output', async () => {
      const {container} = renderToolSpan('output');

      await userEvent.hover(await screen.findByText('[email]'));

      expect(await screen.findByText(/Replaced because of/)).toBeInTheDocument();
      expect(hasAnnotations(container.textContent ?? '')).toBe(false);
    });

    it('copies the tool output without marks', async () => {
      Object.assign(navigator, {clipboard: {writeText: jest.fn().mockResolvedValue('')}});
      renderToolSpan('output');

      await userEvent.click(await screen.findByRole('button', {name: 'Copy output'}));

      expect(navigator.clipboard.writeText).toHaveBeenCalledWith(toolResult);
    });
  });

  describe('input messages', () => {
    function renderChatSpan(messages: Array<{content: string; role: string}>) {
      mockAttributes('chat-span', [
        {name: 'gen_ai.operation.type', type: 'str', value: 'ai_client'},
        {name: 'gen_ai.input.messages', type: 'str', value: JSON.stringify(messages)},
      ]);
      render(
        <ConversationSpanDetail
          node={makeNode('chat-span', 'chat')}
          traceId="trace-id"
          activeTab="input"
          onTabChange={jest.fn()}
        />,
        {organization}
      );
    }

    const longConversation = [
      {role: 'system', content: 'You are a support agent.'},
      {role: 'user', content: 'First question'},
      {role: 'assistant', content: 'First answer'},
      {role: 'user', content: 'Second question'},
      {role: 'assistant', content: 'Second answer'},
      {role: 'user', content: 'Latest question'},
      {role: 'tool', content: 'Tool result'},
    ];

    it('hides the messages before the latest exchange', async () => {
      renderChatSpan(longConversation);

      const button = await screen.findByRole('button', {
        name: 'Show 3 previous messages',
      });
      expect(screen.getByText('You are a support agent.')).toAppearBefore(button);
      expect(button).toAppearBefore(screen.getByText('Second answer'));
      expect(screen.getByText('Second answer')).toAppearBefore(
        screen.getByText('Latest question')
      );
      expect(screen.getByText('Tool result')).toBeInTheDocument();
      expect(screen.queryByText('First question')).not.toBeInTheDocument();
      expect(screen.queryByText('Second question')).not.toBeInTheDocument();
    });

    it('shows every message when expanded', async () => {
      renderChatSpan(longConversation);

      await userEvent.click(
        await screen.findByRole('button', {name: 'Show 3 previous messages'})
      );

      expect(screen.getByText('First question')).toBeInTheDocument();
      expect(screen.getByText('Second question')).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: /previous message/})
      ).not.toBeInTheDocument();
    });

    it.each([
      [
        'a single turn',
        [
          {role: 'system', content: 'You are a support agent.'},
          {role: 'user', content: 'Latest question'},
          {role: 'assistant', content: 'Calling a tool'},
          {role: 'tool', content: 'Tool result'},
        ],
      ],
      [
        'only one message before the previous answer',
        [
          {role: 'system', content: 'You are a support agent.'},
          {role: 'user', content: 'First question'},
          {role: 'assistant', content: 'First answer'},
          {role: 'user', content: 'Latest question'},
        ],
      ],
      [
        'only one earlier message',
        [
          {role: 'system', content: 'You are a support agent.'},
          {role: 'assistant', content: 'How can I help?'},
          {role: 'user', content: 'Latest question'},
        ],
      ],
    ])('shows %s in full', async (_, messages) => {
      renderChatSpan(messages);

      expect(await screen.findByText('Latest question')).toBeInTheDocument();
      for (const message of messages) {
        expect(screen.getByText(message.content)).toBeInTheDocument();
      }
      expect(
        screen.queryByRole('button', {name: /previous message/})
      ).not.toBeInTheDocument();
    });
  });

  it('shows a Decision tab in place of Input and Output on decision spans', async () => {
    mockDecisionAttributes();
    render(
      <ConversationSpanDetail
        node={makeNode('decision-span', 'decide')}
        traceId="trace-id"
        activeTab="output"
        onTabChange={jest.fn()}
      />,
      {organization}
    );

    expect(await screen.findByRole('tab', {name: 'Decision'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    expect(screen.queryByRole('tab', {name: 'Input'})).not.toBeInTheDocument();
    expect(screen.queryByRole('tab', {name: 'Output'})).not.toBeInTheDocument();
    expect(screen.getByText('I cannot log in.')).toBeInTheDocument();
    expect(screen.getByText('authIssue')).toBeInTheDocument();
  });

  it('shows Input on other spans when Decision is selected', async () => {
    mockAttributes('chat-span', [
      {name: 'gen_ai.operation.name', type: 'str', value: 'chat'},
    ]);
    render(
      <ConversationSpanDetail
        node={makeNode('chat-span', 'chat')}
        traceId="trace-id"
        activeTab="decision"
        onTabChange={jest.fn()}
      />,
      {organization}
    );

    expect(await screen.findByRole('tab', {name: 'Input'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    expect(screen.queryByRole('tab', {name: 'Decision'})).not.toBeInTheDocument();
  });

  it('shows an Extraction tab in place of Input and Output on extraction spans', async () => {
    mockExtractionAttributes();
    render(
      <ConversationSpanDetail
        node={makeNode('extraction-span', 'extract')}
        traceId="trace-id"
        activeTab="decision"
        onTabChange={jest.fn()}
      />,
      {organization}
    );

    expect(await screen.findByRole('tab', {name: 'Extraction'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    expect(screen.queryByRole('tab', {name: 'Input'})).not.toBeInTheDocument();
    expect(screen.queryByRole('tab', {name: 'Decision'})).not.toBeInTheDocument();
    expect(screen.getByText('invoice_number')).toBeInTheDocument();
    expect(screen.getByText('invoice_number: INV-2291')).toBeInTheDocument();
  });

  it('shows Input on other spans when Extraction is selected', async () => {
    mockAttributes('chat-span', [
      {name: 'gen_ai.operation.name', type: 'str', value: 'chat'},
    ]);
    render(
      <ConversationSpanDetail
        node={makeNode('chat-span', 'chat')}
        traceId="trace-id"
        activeTab="extraction"
        onTabChange={jest.fn()}
      />,
      {organization}
    );

    expect(await screen.findByRole('tab', {name: 'Input'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    expect(screen.queryByRole('tab', {name: 'Extraction'})).not.toBeInTheDocument();
  });
});
