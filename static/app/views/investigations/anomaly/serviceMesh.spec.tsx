import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {anomalyFixture} from './fixtures';
import {ServiceMesh} from './serviceMesh';
import {buildMesh} from './serviceMeshData';

const trace = 'aa'.repeat(16);
const url = '/organizations/org-slug/events/';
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
    render(<ServiceMesh anomaly={anomalyFixture}>Direct calls</ServiceMesh>);
    expect(await screen.findByText('Calls: payments')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'payments'}));
    expect(screen.getByText('Called by: checkout')).toBeInTheDocument();
    expect(screen.getByText('Calls: cache')).toBeInTheDocument();
    expect(screen.getByText(/payments \/ production · Trigger/)).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'View trace'})).toHaveAttribute(
      'href',
      expect.stringContaining(`/trace/${trace}/`)
    );
    await userEvent.click(screen.getByRole('button', {name: 'Outbound metrics'}));
    expect(screen.getByText('Direct calls')).toBeInTheDocument();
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
    render(<ServiceMesh anomaly={anomalyFixture}>Direct calls</ServiceMesh>);
    expect(
      await screen.findByText('Could not load the service mesh.')
    ).toBeInTheDocument();
    expect(screen.getByText('Direct calls')).toBeInTheDocument();
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({query: `trace:[${trace}]`})],
      body: {data: [root, payment]},
    });
    await userEvent.click(screen.getByRole('button', {name: 'Retry'}));
    expect(await screen.findByText('Calls: payments')).toBeInTheDocument();
  });
});
