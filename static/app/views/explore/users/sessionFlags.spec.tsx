import type {HealthMarker, SessionRow} from 'sentry/views/explore/sessions/types';

import {getSessionFlags} from './sessionFlags';
import {describeItem, getSpanId, isProblem} from './sessionTimeline';
import type {TelemetryItem} from './types';

function SessionRowFixture(params: Partial<SessionRow> = {}): SessionRow {
  return {
    sessionId: '6361289d-8b9b-49eb-ad8e-3dd10d34df7f',
    projectId: 2,
    status: 'exited',
    healthy: true,
    errors: 0,
    startedAt: '2026-12-21T17:47:13+00:00',
    lastSeenAt: '2026-12-21T17:52:13+00:00',
    duration: 300,
    user: {id: 'cust-4217', email: null, username: null},
    errorEventCount: 0,
    issueIds: [],
    conversationIds: [],
    markers: [],
    flags: {},
    release: 'demo@1.0.0',
    environment: 'production',
    lifecycle: 'session',
    endReason: null,
    replayId: null,
    sdkName: null,
    osName: null,
    browserName: null,
    country: null,
    mcpSessionId: null,
    mcpClientName: null,
    mcpClientVersion: null,
    parentId: null,
    ...params,
  };
}

function MarkerFixture(params: Partial<HealthMarker>): HealthMarker {
  return {
    id: '1',
    name: 'Checkout failed',
    query: 'span.op:checkout',
    kind: 'session',
    projectId: null,
    isDefault: false,
    createdBy: null,
    dateCreated: null,
    ...params,
  };
}

function ItemFixture(params: Partial<TelemetryItem>): TelemetryItem {
  return {
    kind: 'span',
    itemId: '0000000000000000a1b2c3d4e5f60718',
    projectId: 2,
    traceId: 'b'.repeat(32),
    timestamp: '2026-12-21T17:48:00+00:00',
    summary: {},
    attributes: null,
    ...params,
  };
}

describe('getSessionFlags', () => {
  it('flags nothing on a healthy session', () => {
    expect(getSessionFlags({session: SessionRowFixture()})).toEqual([]);
  });

  it('flags a crash, rage clicks, markers and matched classifiers, worst first', () => {
    const flags = getSessionFlags({
      session: SessionRowFixture({status: 'crashed', errors: 1}),
      rageClicks: 3,
      markers: [
        MarkerFixture({id: 'crashed', name: 'Crashed', query: 'session.status:crashed'}),
        MarkerFixture({id: '7', name: 'Checkout failed'}),
      ],
      classifiers: [
        {
          classifierId: 'frustrated',
          name: 'User frustrated',
          label: 'true',
          outputType: 'binary',
          resultAttribute: 'sentry.enrichment.frustrated',
        },
        {
          classifierId: 'refusal',
          name: 'Refusal',
          label: 'false',
          outputType: 'binary',
          resultAttribute: 'sentry.enrichment.refusal',
        },
      ],
    });

    // The Crashed marker restates the status, and an unmatched classifier is no flag.
    expect(flags.map(flag => flag.label)).toEqual([
      'Crashed',
      '3 rage clicks',
      'Checkout failed',
      'User frustrated',
    ]);
    expect(flags.map(flag => flag.kind)).toEqual([
      'crashed',
      'rage-clicks',
      'marker',
      'classifier',
    ]);
  });

  it('flags errors on a session whose status is still ok', () => {
    const flags = getSessionFlags({
      session: SessionRowFixture({status: 'ok', errors: 2}),
    });
    expect(flags).toEqual([
      expect.objectContaining({kind: 'errored', label: '2 errors', variant: 'warning'}),
    ]);
  });
});

describe('session timeline items', () => {
  it('describes each kind in one line', () => {
    expect(
      describeItem(
        ItemFixture({
          kind: 'session',
          summary: {
            'session.status': 'crashed',
            'session.errors': 1,
            'session.end_reason': 'crash',
          },
        })
      )
    ).toBe('Session crashed · 1 error · ended by crash');
    expect(
      describeItem(ItemFixture({summary: {op: 'http.client', description: 'POST /pay'}}))
    ).toBe('http.client · POST /pay');
    expect(
      describeItem(ItemFixture({summary: {'gen_ai.tool.name': 'refund_lookup'}}))
    ).toBe('Tool call refund_lookup');
    expect(
      describeItem(ItemFixture({kind: 'log', summary: {body: 'payment failed'}}))
    ).toBe('payment failed');
    expect(
      describeItem(
        ItemFixture({kind: 'metric', summary: {metric_name: 'cart', value: 3}})
      )
    ).toBe('cart = 3');
  });

  it('marks failed spans, error logs, errors and unhealthy updates as problems', () => {
    expect(isProblem(ItemFixture({summary: {status: 'internal_error'}}))).toBe(true);
    expect(isProblem(ItemFixture({summary: {status: 'ok'}}))).toBe(false);
    expect(isProblem(ItemFixture({kind: 'log', summary: {severity_text: 'ERROR'}}))).toBe(
      true
    );
    expect(isProblem(ItemFixture({kind: 'error'}))).toBe(true);
    expect(
      isProblem(ItemFixture({kind: 'session', summary: {'session.status': 'exited'}}))
    ).toBe(false);
  });

  it('takes the span id from the end of the item id', () => {
    expect(getSpanId(ItemFixture({}))).toBe('a1b2c3d4e5f60718');
  });
});
