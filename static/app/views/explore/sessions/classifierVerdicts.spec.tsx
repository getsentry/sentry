import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {groupVerdicts} from 'sentry/views/explore/users/sessionTimeline';
import type {TelemetryItem} from 'sentry/views/explore/users/types';

import {
  ClassifierChips,
  describeEvidence,
  getMatchedVerdicts,
  LocalRulesBadge,
  VerdictDetail,
  verdictFromSummary,
} from './classifierVerdicts';
import type {SessionVerdict} from './types';

const organization = OrganizationFixture({features: ['sessions-v2']});

function VerdictFixture(params: Partial<SessionVerdict> = {}): SessionVerdict {
  return {
    attribute: 'user_frustrated',
    label: 'User frustrated',
    matched: true,
    probability: 0.95,
    threshold: 0.8,
    polarity: 'negative',
    model: 'local-rules',
    conversationId: 'conv-1',
    traceId: 'b'.repeat(32),
    spanId: 'a1b2c3d4e5f60718',
    timestamp: '2026-12-21T17:48:00+00:00',
    evidence: {kind: 'message', role: 'user', excerpt: 'this is useless'},
    ...params,
  };
}

describe('classifier verdicts', () => {
  it('chips the matched verdicts, bad news first, with the local rules badge', () => {
    render(
      <ClassifierChips
        verdicts={[
          VerdictFixture({
            attribute: 'praise',
            label: 'User praised agent',
            polarity: 'positive',
          }),
          VerdictFixture(),
          VerdictFixture({attribute: 'refused', label: 'Agent refused', matched: false}),
        ]}
      />,
      {organization}
    );

    const chips = screen.getByLabelText('Classifier verdicts');
    expect(chips).toHaveTextContent('User frustrated');
    expect(chips).toHaveTextContent('User praised agent');
    expect(chips).not.toHaveTextContent('Agent refused');
    expect(screen.getByTestId('local-rules-badge')).toHaveTextContent('Local rules');
  });

  it('has no badge for Seer’s verdicts', () => {
    render(<ClassifierChips verdicts={[VerdictFixture({model: 'seer'})]} />, {
      organization,
    });
    expect(screen.queryByTestId('local-rules-badge')).not.toBeInTheDocument();
    render(<LocalRulesBadge model={null} />, {organization});
    expect(screen.queryByTestId('local-rules-badge')).not.toBeInTheDocument();
  });

  it('shows a verdict with its probability, evidence and links', () => {
    render(<VerdictDetail verdict={VerdictFixture()} />, {organization});

    expect(screen.getByText('Matched')).toBeInTheDocument();
    expect(screen.getByText('p = 95% (threshold 80%)')).toBeInTheDocument();
    expect(screen.getByText('“this is useless”')).toBeInTheDocument();
    expect(screen.getByRole('link', {name: 'Conversation'})).toBeInTheDocument();
    expect(screen.getByRole('link', {name: 'Trace'})).toHaveAttribute(
      'href',
      expect.stringContaining(`/trace/${'b'.repeat(32)}/`)
    );
  });

  it('describes failed tool calls', () => {
    expect(
      describeEvidence({
        kind: 'tool_calls',
        total: 3,
        calls: [
          {spanId: 't1', tool: 'refund_lookup', status: 'internal_error'},
          {spanId: 't2', tool: 'order_status', status: 'unavailable'},
        ],
      })
    ).toBe(
      '3 failed tool calls: refund_lookup (internal_error), order_status (unavailable), +1'
    );
    expect(describeEvidence({kind: 'conversation'})).toBe('The whole conversation');
  });

  it('keeps one matched verdict per classifier', () => {
    expect(
      getMatchedVerdicts([VerdictFixture(), VerdictFixture({conversationId: 'conv-2'})])
    ).toHaveLength(1);
  });

  it('places a verdict under the span it is about', () => {
    const span: TelemetryItem = {
      kind: 'span',
      itemId: '0000000000000000a1b2c3d4e5f60718',
      projectId: 2,
      traceId: 'b'.repeat(32),
      timestamp: '2026-12-21T17:48:00+00:00',
      summary: {},
      attributes: null,
    };
    const summary = {
      'classifier.name': 'user_frustrated',
      'classifier.label': 'User frustrated',
      'classifier.matched': 'true',
      'classifier.probability': 0.95,
      'classifier.span_id': 'a1b2c3d4e5f60718',
      'classifier.evidence': '{"kind":"message","role":"user","excerpt":"useless"}',
    };
    const verdict: TelemetryItem = {
      ...span,
      kind: 'classifier',
      itemId: 'c'.repeat(32),
      summary,
    };
    const elsewhere: TelemetryItem = {
      ...verdict,
      itemId: 'd'.repeat(32),
      summary: {...summary, 'classifier.span_id': 'ffffffffffffffff'},
    };

    const {verdictsBySpan, anchored} = groupVerdicts([span, verdict, elsewhere]);

    expect(anchored).toEqual(new Set(['c'.repeat(32)]));
    expect(verdictsBySpan.get('a1b2c3d4e5f60718')?.[0]?.evidence).toEqual({
      kind: 'message',
      role: 'user',
      excerpt: 'useless',
    });
    expect(verdictFromSummary({}, 'x', 'y')).toBeNull();
  });
});
