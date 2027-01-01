import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import type {AITraceSpanNode} from 'sentry/views/insights/pages/agents/utils/types';
import {SpanFields} from 'sentry/views/insights/types';
import {isEAPSpanNode} from 'sentry/views/performance/traceDetails/traceGuards';
import {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {
  makeEAPSpan,
  makeEAPTrace,
} from 'sentry/views/performance/traceDetails/traceModels/traceTreeTestUtils';

import {AiSpansSplitView, TraceAiSpans} from './traceAiSpans';

function makeAiNodes(ids: string[]): AITraceSpanNode[] {
  const tree = TraceTree.FromTrace(
    makeEAPTrace(
      ids.map(id =>
        makeEAPSpan({
          event_id: id,
          op: 'gen_ai.invoke_agent',
          description: id,
          start_timestamp: 1000,
          end_timestamp: 1000.5,
          additional_attributes: {
            [SpanFields.GEN_AI_OPERATION_TYPE]: 'agent',
            [SpanFields.GEN_AI_AGENT_NAME]: id,
          },
        })
      )
    ),
    {organization: OrganizationFixture(), replay: null}
  );
  return tree.root.findAllChildren<AITraceSpanNode>((node): node is AITraceSpanNode =>
    isEAPSpanNode(node)
  );
}

const organization = OrganizationFixture();
const originalUrl = window.location.href;

beforeEach(() => {
  Element.prototype.scrollTo = jest.fn();
  Element.prototype.scrollIntoView = jest.fn();
  MockApiClient.clearMockResponses();
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/trace/trace-id/`,
    body: [],
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/projects/`,
    body: [],
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/events/`,
    body: {data: []},
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/trace-items/attributes/`,
    body: [],
  });
});

afterEach(() => {
  window.history.replaceState({}, '', originalUrl);
});

describe('TraceAiSpans', () => {
  const initialRouterConfig = {
    location: {
      pathname: '/performance/trace/trace-id/',
      query: {tab: 'ai-spans', node: ['span-first-agent', 'txn-root']},
    },
  };

  it('links to the waterfall tab of the current trace when rendered', () => {
    render(
      <TraceAiSpans
        traceSlug="trace-id"
        nodes={makeAiNodes(['first-agent'])}
        isLoading={false}
        error={false}
      />,
      {organization, initialRouterConfig}
    );

    expect(screen.getByRole('button', {name: 'View in Full Trace'})).toHaveAttribute(
      'href',
      '/performance/trace/trace-id/?node=span-first-agent&node=txn-root&tab=waterfall'
    );
  });

  it('replaces the node in the URL when a span is selected', async () => {
    const {router} = render(
      <TraceAiSpans
        traceSlug="trace-id"
        nodes={makeAiNodes(['first-agent', 'second-agent'])}
        isLoading={false}
        error={false}
      />,
      {organization, initialRouterConfig}
    );

    await userEvent.click(screen.getByRole('button', {name: /^second-agent/}));

    await waitFor(() => expect(router.location.query.node).toBe('span-second-agent'));
    expect(router.location.query.tab).toBe('ai-spans');
    expect(router.historyAction).toBe('REPLACE');
  });

  it('scrolls to the span selected in the URL when rendered', () => {
    window.history.replaceState({}, '', '/?node=span-second-agent');
    const scrollIntoView = jest.fn();
    Element.prototype.scrollIntoView = scrollIntoView;

    render(
      <TraceAiSpans
        traceSlug="trace-id"
        nodes={makeAiNodes(['first-agent', 'second-agent'])}
        isLoading={false}
        error={false}
      />,
      {organization, initialRouterConfig}
    );

    expect(scrollIntoView).toHaveBeenCalledTimes(1);
    expect(scrollIntoView.mock.contexts[0]).toContainElement(
      screen.getByRole('button', {name: /^second-agent/})
    );
  });

  it('does not scroll when the URL selects no AI span', () => {
    window.history.replaceState({}, '', '/?node=txn-root');
    const scrollIntoView = jest.fn();
    Element.prototype.scrollIntoView = scrollIntoView;

    render(
      <TraceAiSpans
        traceSlug="trace-id"
        nodes={makeAiNodes(['first-agent', 'second-agent'])}
        isLoading={false}
        error={false}
      />,
      {organization, initialRouterConfig}
    );

    expect(scrollIntoView).not.toHaveBeenCalled();
  });
});

describe('AiSpansSplitView', () => {
  beforeEach(() => {
    jest.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(1000);
  });

  it('scrolls to the span selected in the URL when rendered', () => {
    window.history.replaceState({}, '', '/?node=span-second-agent');
    const scrollIntoView = jest.fn();
    Element.prototype.scrollIntoView = scrollIntoView;

    render(
      <AiSpansSplitView
        traceSlug="trace-id"
        nodes={makeAiNodes(['first-agent', 'second-agent'])}
      />,
      {organization}
    );

    expect(scrollIntoView).toHaveBeenCalledTimes(1);
    expect(scrollIntoView.mock.contexts[0]).toContainElement(
      screen.getByRole('button', {name: /^second-agent/})
    );
  });

  it('does not scroll when the URL selects no AI span', () => {
    window.history.replaceState({}, '', '/?node=txn-root');
    const scrollIntoView = jest.fn();
    Element.prototype.scrollIntoView = scrollIntoView;

    render(
      <AiSpansSplitView
        traceSlug="trace-id"
        nodes={makeAiNodes(['first-agent', 'second-agent'])}
      />,
      {organization}
    );

    expect(scrollIntoView).not.toHaveBeenCalled();
  });

  it('shows span details in a bottom sheet when narrow and the user selects a span', async () => {
    jest.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(398);
    const {router} = render(
      <AiSpansSplitView
        traceSlug="trace-id"
        nodes={makeAiNodes(['first-agent', 'second-agent'])}
      />,
      {organization}
    );

    const span = screen.getByRole('button', {name: /^second-agent/});
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    await userEvent.click(span);
    const sheet = await screen.findByRole('dialog', {name: 'Span details'});
    expect(within(sheet).getByText('second-agent')).toBeInTheDocument();
    await waitFor(() => expect(router.location.query.node).toBe('span-second-agent'));

    await userEvent.click(within(sheet).getByRole('button', {name: 'Close'}));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    await waitFor(() => expect(router.location.query.node).toBeUndefined());
  });
});
