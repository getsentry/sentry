import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {Spread, type Change} from './changes';
import {anomalyFixture, evaluationFixture, rootSeries} from './fixtures';
import {buildMesh} from './serviceMeshData';

const trace = 'aa'.repeat(16);
const url = '/organizations/org-slug/events/';
const trigger: Change = {
  dimension: rootSeries.dimensionValue,
  signal: rootSeries.signal,
  name: 'Calls to payments.example.com',
  label: '4× slower',
  detectedAt: anomalyFixture.detectedAt,
  evaluation: evaluationFixture(),
  loading: false,
};
const deliverySeries = {...rootSeries, dimensionValue: 'delivery.example.com'};
const deliveryOpen = {...evaluationFixture().opens[1]!, series: deliverySeries};
const props = {
  anomaly: anomalyFixture,
  service: 'checkout',
  changes: [trigger],
  additionalOpens: [deliveryOpen],
};
const root = {
  trace,
  project: 'checkout',
  'project.id': 7,
  environment: 'production',
  timestamp: '2026-12-08T09:31:00Z',
  span_id: 'a',
  parent_span: null,
  'span.domain': 'payments.example.com',
};
const payment = {
  ...root,
  project: 'payments',
  'project.id': 8,
  span_id: 'b',
  parent_span: 'a',
  'span.domain': null,
};
const cache = {
  ...payment,
  project: 'cache',
  'project.id': 9,
  span_id: 'c',
  parent_span: 'b',
};

function sampleDistributedTrace() {
  MockApiClient.addMockResponse({
    url,
    match: [
      MockApiClient.matchQuery({
        project: '7',
        environment: 'production',
        query: 'span.op:http.client span.domain:"payments.example.com"',
        start: anomalyFixture.evidence.startedAt,
        end: '2026-12-08T09:34:00.000Z',
      }),
    ],
    body: {data: [{trace}, {trace}]},
  });
  MockApiClient.addMockResponse({
    url,
    match: [
      MockApiClient.matchQuery({project: -1, query: `trace:[${trace}] !project.id:7`}),
    ],
    body: {data: [{trace}]},
  });
}

describe('Service mesh', () => {
  it('shows callers and downstream services and opens a trace for a selected service', async () => {
    sampleDistributedTrace();
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({project: -1, query: `trace:[${trace}]`})],
      body: {data: [cache, payment, root]},
    });
    render(<Spread {...props} />);
    expect(await screen.findByText('Calls: payments')).toBeInTheDocument();
    expect(
      screen.queryByRole('img', {name: /Calls to payments/})
    ).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'checkout'}));
    expect(screen.getByRole('img', {name: /Calls to payments/})).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'checkout'}));
    expect(
      screen.queryByRole('img', {name: /Calls to payments/})
    ).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'payments'}));
    expect(screen.getByRole('img', {name: /Calls to payments/})).toBeInTheDocument();
    expect(screen.getByText('Called by: checkout')).toBeInTheDocument();
    expect(screen.getByText('Calls: cache')).toBeInTheDocument();
    expect(screen.getByText(/payments \/ production · Trigger/)).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'View trace'})).toHaveAttribute(
      'href',
      expect.stringContaining(`/trace/${trace}/`)
    );
    await userEvent.click(screen.getByRole('button', {name: 'Outbound metrics'}));
    expect(screen.getByText('Outbound dependencies')).toBeInTheDocument();
  });

  it('keeps trigger and concurrent calls marked when selecting an unrelated service', async () => {
    sampleDistributedTrace();
    const delivery = {
      ...payment,
      project: 'courier',
      'project.id': 10,
      span_id: 'e',
      parent_span: 'd',
    };
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({query: `trace:[${trace}]`})],
      body: {
        data: [
          root,
          {...root, span_id: 'd', 'span.domain': 'delivery.example.com'},
          {...payment, 'span.domain': 'delivery.example.com'},
          cache,
          delivery,
          {...payment, span_id: 'f', parent_span: 'd'},
        ],
      },
    });
    const replay = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/anomaly-detection/series/evaluate/',
      match: [
        MockApiClient.matchQuery({
          ...deliverySeries,
          projectId: '7',
          detectedAt: anomalyFixture.detectedAt,
          startedAt: anomalyFixture.evidence.startedAt,
        }),
      ],
      body: evaluationFixture(deliverySeries, 360, 2),
    });
    render(<Spread {...props} />);
    const courier = await screen.findByRole('button', {name: 'courier'});
    expect(replay).not.toHaveBeenCalled();
    await userEvent.click(courier);
    expect(
      await screen.findByRole('img', {
        name: /Calls to delivery.example.com.*At detection: 360/,
      })
    ).toBeInTheDocument();
    expect(
      screen.getByText('Calls to delivery.example.com: Latency increased')
    ).toBeInTheDocument();
    const unrelated = screen.getByRole('button', {name: 'cache'});
    await userEvent.click(unrelated);
    expect(unrelated).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText(/No matching anomaly data/)).toBeInTheDocument();
    expect(
      screen.queryByRole('img', {name: /Calls to delivery/})
    ).not.toBeInTheDocument();
    expect(unrelated).not.toHaveAttribute('aria-description');
    expect(courier).toHaveAttribute(
      'aria-description',
      'Concurrent · delivery.example.com · Latency increased'
    );
    expect(screen.getByRole('button', {name: 'payments'})).toHaveAttribute(
      'aria-description',
      'Trigger · payments.example.com · 4× slower'
    );
    const mesh = within(screen.getByRole('group', {name: 'Services'}));
    expect(mesh.getByText('Trigger')).toBeInTheDocument();
    expect(mesh.getByText('Concurrent')).toBeInTheDocument();
    expect(screen.queryByText(/Calls to delivery.example.com:/)).not.toBeInTheDocument();
    await userEvent.click(courier);
    expect(screen.getByRole('img', {name: /Calls to delivery/})).toBeInTheDocument();
    expect(replay).toHaveBeenCalledTimes(1);
  });

  it('keeps upstream edges, shared dependencies and cycles without duplicating services', () => {
    const caller = {...root, project: 'web', 'project.id': 1, span_id: 'z'};
    const mesh = buildMesh(
      [
        caller,
        {...root, parent_span: 'z'},
        payment,
        cache,
        {...cache, span_id: 'd', parent_span: 'a'},
        {...payment, span_id: 'e', parent_span: 'c'},
        cache,
      ],
      anomalyFixture
    )!;
    expect(
      mesh.columns
        .flat()
        .map(node => node.name)
        .sort()
    ).toEqual(['cache', 'checkout', 'payments', 'web']);
    expect(mesh.nodes.get(mesh.root)?.callers).toEqual(new Set(['1:production']));
    expect(mesh.nodes.get('9:production')?.callers).toEqual(
      new Set(['7:production', '8:production'])
    );
    expect(mesh.nodes.get('9:production')?.calls).toEqual(new Set(['8:production']));
  });

  it('never joins span IDs across traces or treats a missing parent as a call', () => {
    const other = {...payment, trace: 'bb'.repeat(16)};
    expect(buildMesh([root, other, cache], anomalyFixture)).toBeNull();
    expect(
      buildMesh([root, {...payment, parent_span: 'missing'}, cache], anomalyFixture)
    ).toBeNull();
    expect(
      buildMesh([{...root, environment: 'test'}, payment], anomalyFixture)
    ).toBeNull();
  });

  it('keeps direct evidence available when distributed spans cannot be fetched', async () => {
    sampleDistributedTrace();
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({query: `trace:[${trace}]`})],
      statusCode: 503,
    });
    render(<Spread {...props} />);
    expect(
      await screen.findByText('Could not load the service mesh.')
    ).toBeInTheDocument();
    expect(screen.getByText('Outbound dependencies')).toBeInTheDocument();
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({query: `trace:[${trace}]`})],
      body: {data: [root, payment]},
    });
    await userEvent.click(screen.getByRole('button', {name: 'Retry'}));
    expect(await screen.findByText('Calls: payments')).toBeInTheDocument();
  });
});
