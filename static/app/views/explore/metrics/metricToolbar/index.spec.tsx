import {type ReactNode, useCallback, useState} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  act,
  cleanup,
  render,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {MetricsQueryParamsProvider} from 'sentry/views/explore/metrics/metricsQueryParams';
import {MetricToolbar} from 'sentry/views/explore/metrics/metricToolbar';
import {MultiMetricsQueryParamsProvider} from 'sentry/views/explore/metrics/multiMetricsQueryParams';
import {Mode} from 'sentry/views/explore/queryParams/mode';
import {ReadableQueryParams} from 'sentry/views/explore/queryParams/readableQueryParams';
import {
  VisualizeEquation,
  VisualizeFunction,
} from 'sentry/views/explore/queryParams/visualize';
import type {EventValidationData} from 'sentry/views/explore/utils/validateEventParamsOptions';

import {Filter} from './filter';

jest.mock('sentry/views/explore/components/traceItemSearchQueryBuilder', () => {
  const actual = jest.requireActual(
    'sentry/views/explore/components/traceItemSearchQueryBuilder'
  );

  return {
    ...actual,
    TraceItemSearchQueryBuilder: (props: {
      arrayAttributes?: Record<string, unknown>;
      disabled?: boolean;
      invalidFilterKeys?: string[];
      numberAttributes?: Record<string, unknown>;
    }) => (
      <div
        data-array-attributes={Object.keys(props.arrayAttributes ?? {}).join(',')}
        data-disabled={String(props.disabled ?? false)}
        data-invalid-filter-keys={props.invalidFilterKeys?.join(',') ?? ''}
        data-number-attributes={Object.keys(props.numberAttributes ?? {}).join(',')}
        data-test-id="metrics-filter-search"
      />
    ),
  };
});

function Wrapper({
  children,
  queryParams,
}: {
  children: ReactNode;
  queryParams: ReadableQueryParams;
}) {
  return (
    <MultiMetricsQueryParamsProvider>
      <MetricsQueryParamsProvider
        traceMetric={{name: 'test_metric', type: 'distribution'}}
        queryParams={queryParams}
        setQueryParams={() => {}}
        removeMetric={() => {}}
        setTraceMetric={() => {}}
      >
        {children}
      </MetricsQueryParamsProvider>
    </MultiMetricsQueryParamsProvider>
  );
}

function StatefulWrapper({
  children,
  initialQueryParams,
  onQueryParamsChange,
}: {
  children: ReactNode;
  initialQueryParams: ReadableQueryParams;
  onQueryParamsChange: (queryParams: ReadableQueryParams) => void;
}) {
  const [queryParams, setQueryParams] = useState(initialQueryParams);
  const handleQueryParamsChange = useCallback(
    (nextQueryParams: ReadableQueryParams) => {
      setQueryParams(nextQueryParams);
      onQueryParamsChange(nextQueryParams);
    },
    [onQueryParamsChange]
  );

  return (
    <MultiMetricsQueryParamsProvider>
      <MetricsQueryParamsProvider
        traceMetric={{name: 'test_metric', type: 'distribution'}}
        queryParams={queryParams}
        setQueryParams={handleQueryParamsChange}
        removeMetric={() => {}}
        setTraceMetric={() => {}}
      >
        {children}
      </MetricsQueryParamsProvider>
    </MultiMetricsQueryParamsProvider>
  );
}

function makeValidationBody(fields: EventValidationData['field']): EventValidationData {
  return {
    dataset: [],
    environment: [],
    field: fields,
    orderby: [],
    projects: [],
    query: {error: null, fields: [], valid: true},
    valid: fields.every(field => field.valid),
  };
}

describe('MetricToolbar', () => {
  let mockAttributesRequest: jest.Mock;

  beforeEach(() => {
    mockAttributesRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [],
    });
    MockApiClient.addMockResponse({url: '/organizations/org-slug/events/', body: []});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/recent-searches/',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/validate/',
      body: makeValidationBody([]),
    });
  });

  it('renders group by selector for equation visualizations', async () => {
    const organization = OrganizationFixture({features: ['tracemetrics-enabled']});

    const queryParams = new ReadableQueryParams({
      extrapolate: true,
      mode: Mode.AGGREGATE,
      query: '',
      cursor: '',
      fields: ['id', 'timestamp'],
      sortBys: [{field: 'timestamp', kind: 'desc'}],
      aggregateCursor: '',
      aggregateFields: [new VisualizeEquation('equation|A + B')],
      aggregateSortBys: [{field: 'equation|A + B', kind: 'desc'}],
    });

    render(
      <MetricToolbar
        traceMetric={{name: 'test_metric', type: 'distribution'}}
        queryLabel="ƒ1"
        referenceMap={{A: 'sum(value)', B: 'avg(value)'}}
      />,
      {
        organization,
        additionalWrapper: ({children}: {children: ReactNode}) => (
          <Wrapper queryParams={queryParams}>{children}</Wrapper>
        ),
      }
    );

    expect(await screen.findByRole('button', {name: /Group by/})).toBeInTheDocument();

    // The query is left undefined for the attributes request because
    // we currently don't filter the attributes for equations.
    expect(mockAttributesRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/trace-items/attributes/',
      expect.objectContaining({
        query: expect.objectContaining({
          itemType: 'tracemetrics',
          attributeType: ['string', 'number', 'boolean'],
        }),
      })
    );
  });

  it('renders group by selector for function visualizations', async () => {
    const organization = OrganizationFixture({features: ['tracemetrics-enabled']});

    const queryParams = new ReadableQueryParams({
      extrapolate: true,
      mode: Mode.SAMPLES,
      query: '',
      cursor: '',
      fields: ['id', 'timestamp'],
      sortBys: [{field: 'timestamp', kind: 'desc'}],
      aggregateCursor: '',
      aggregateFields: [
        new VisualizeFunction('sum(value,test_metric,distribution,none)'),
      ],
      aggregateSortBys: [
        {field: 'sum(value,test_metric,distribution,none)', kind: 'desc'},
      ],
    });

    render(
      <MetricToolbar
        traceMetric={{name: 'test_metric', type: 'distribution'}}
        queryLabel="A"
      />,
      {
        organization,
        additionalWrapper: ({children}: {children: ReactNode}) => (
          <Wrapper queryParams={queryParams}>{children}</Wrapper>
        ),
      }
    );

    expect(await screen.findByRole('button', {name: /Group by/})).toBeInTheDocument();
  });

  it('disables group by selector while trace item attributes are loading', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [],
      asyncDelay: 50,
    });

    const organization = OrganizationFixture({features: ['tracemetrics-enabled']});

    const queryParams = new ReadableQueryParams({
      extrapolate: true,
      mode: Mode.SAMPLES,
      query: '',
      cursor: '',
      fields: ['id', 'timestamp'],
      sortBys: [{field: 'timestamp', kind: 'desc'}],
      aggregateCursor: '',
      aggregateFields: [
        new VisualizeFunction('sum(value,loading_group_metric,distribution,none)'),
      ],
      aggregateSortBys: [
        {field: 'sum(value,loading_group_metric,distribution,none)', kind: 'desc'},
      ],
    });

    render(
      <MetricToolbar
        traceMetric={{name: 'loading_group_metric', type: 'distribution'}}
        queryLabel="A"
      />,
      {
        organization,
        additionalWrapper: ({children}: {children: ReactNode}) => (
          <Wrapper queryParams={queryParams}>{children}</Wrapper>
        ),
      }
    );

    expect(screen.getByRole('button', {name: /Group by/})).toBeDisabled();

    await waitFor(() => {
      expect(screen.getByRole('button', {name: /Group by/})).toBeEnabled();
    });
  });

  it('uses validated field type for the selected group by', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/validate/',
      body: makeValidationBody([
        {attrType: 'number', error: null, name: 'custom.measurement', valid: true},
      ]),
    });

    const queryParams = new ReadableQueryParams({
      extrapolate: true,
      mode: Mode.AGGREGATE,
      query: '',
      cursor: '',
      fields: ['id', 'timestamp'],
      sortBys: [{field: 'timestamp', kind: 'desc'}],
      aggregateCursor: '',
      aggregateFields: [
        {groupBy: 'custom.measurement'},
        new VisualizeFunction('sum(value,test_metric,distribution,none)'),
      ],
      aggregateSortBys: [
        {field: 'sum(value,test_metric,distribution,none)', kind: 'desc'},
      ],
    });

    render(
      <MetricToolbar
        traceMetric={{name: 'test_metric', type: 'distribution'}}
        queryLabel="A"
      />,
      {
        additionalWrapper: ({children}: {children: ReactNode}) => (
          <Wrapper queryParams={queryParams}>{children}</Wrapper>
        ),
      }
    );

    await userEvent.click(
      await screen.findByRole('button', {name: /custom.measurement/})
    );
    const option = await screen.findByRole('option', {name: 'custom.measurement'});
    expect(option).toHaveTextContent('number');
  });

  it('does not render unvalidated selected group bys while validation loads', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/validate/',
      asyncDelay: 50,
      body: makeValidationBody([
        {
          attrType: null,
          error: 'Invalid attribute',
          name: 'invalid.attribute',
          valid: false,
        },
      ]),
    });

    const queryParams = new ReadableQueryParams({
      extrapolate: true,
      mode: Mode.AGGREGATE,
      query: '',
      cursor: '',
      fields: ['id', 'timestamp'],
      sortBys: [{field: 'timestamp', kind: 'desc'}],
      aggregateCursor: '',
      aggregateFields: [
        {groupBy: 'invalid.attribute'},
        new VisualizeFunction('sum(value,test_metric,distribution,none)'),
      ],
      aggregateSortBys: [
        {field: 'sum(value,test_metric,distribution,none)', kind: 'desc'},
      ],
    });

    render(
      <MetricToolbar
        traceMetric={{name: 'test_metric', type: 'distribution'}}
        queryLabel="A"
      />,
      {
        additionalWrapper: ({children}: {children: ReactNode}) => (
          <Wrapper queryParams={queryParams}>{children}</Wrapper>
        ),
      }
    );

    expect(
      screen.queryByRole('button', {name: /invalid.attribute/})
    ).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: /Group by/})).toBeDisabled();

    await waitFor(() => {
      expect(screen.getByRole('button', {name: /Group by/})).toBeEnabled();
    });
  });

  describe('does not remove selected group bys using placeholder validation data with fake timers', () => {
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

    it('does not remove selected group bys using placeholder validation data', async () => {
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      const delayedValidateMock = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/validate/',
        asyncDelay: 1000,
        body: makeValidationBody([
          {
            attrType: null,
            error: 'Invalid attribute',
            name: 'invalid.attribute',
            valid: false,
          },
        ]),
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/validate/',
        match: [
          (_url, options) => JSON.stringify(options.query?.field).includes('valid.first'),
        ],
        body: makeValidationBody([
          {attrType: 'string', error: null, name: 'valid.first', valid: true},
          {
            attrType: null,
            error: 'Invalid attribute',
            name: 'invalid.attribute',
            valid: false,
          },
        ]),
      });

      const visualize = new VisualizeFunction('sum(value,test_metric,distribution,none)');
      const initialQueryParams = new ReadableQueryParams({
        extrapolate: true,
        mode: Mode.AGGREGATE,
        query: '',
        cursor: '',
        fields: ['id', 'timestamp'],
        sortBys: [{field: 'timestamp', kind: 'desc'}],
        aggregateCursor: '',
        aggregateFields: [{groupBy: 'valid.first'}, visualize],
        aggregateSortBys: [{field: visualize.yAxis, kind: 'desc'}],
      });
      const nextQueryParams = initialQueryParams.replace({
        aggregateFields: [{groupBy: 'invalid.attribute'}, visualize],
      });
      let currentGroupBys: readonly string[] = [];

      function Component() {
        const [queryParams, setQueryParams] = useState(initialQueryParams);
        // oxlint-disable-next-line react/globals -- Test captures the hook result in an outer variable to assert on it.
        currentGroupBys = queryParams.groupBys;

        return (
          <MultiMetricsQueryParamsProvider>
            <button type="button" onClick={() => setQueryParams(nextQueryParams)}>
              Load invalid group by
            </button>
            <MetricsQueryParamsProvider
              traceMetric={{name: 'test_metric', type: 'distribution'}}
              queryParams={queryParams}
              setQueryParams={setQueryParams}
              removeMetric={() => {}}
              setTraceMetric={() => {}}
            >
              <MetricToolbar
                traceMetric={{name: 'test_metric', type: 'distribution'}}
                queryLabel="A"
              />
            </MetricsQueryParamsProvider>
          </MultiMetricsQueryParamsProvider>
        );
      }

      render(<Component />);

      expect(
        await screen.findByRole('button', {name: /valid.first/})
      ).toBeInTheDocument();
      await user.click(screen.getByRole('button', {name: 'Load invalid group by'}));

      await waitFor(() => expect(delayedValidateMock).toHaveBeenCalled());
      expect(currentGroupBys).toEqual(['invalid.attribute']);

      await act(() => jest.advanceTimersByTimeAsync(999));
      expect(currentGroupBys).toEqual(['invalid.attribute']);
      await act(() => jest.advanceTimersByTimeAsync(1));
      await waitFor(() => expect(currentGroupBys).toEqual([]));
    });
  });

  it('removes invalid selected group bys and preserves empty values', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/validate/',
      body: makeValidationBody([
        {
          attrType: null,
          error: 'Invalid attribute',
          name: 'invalid.attribute',
          valid: false,
        },
      ]),
      match: [
        (_url, options) =>
          JSON.stringify(options.query?.field).includes('invalid.attribute'),
      ],
    });
    const cleanedValidateMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/validate/',
      body: makeValidationBody([]),
      match: [
        (_url, options) =>
          !JSON.stringify(options.query?.field).includes('invalid.attribute'),
      ],
    });

    const queryParams = new ReadableQueryParams({
      extrapolate: true,
      mode: Mode.AGGREGATE,
      query: '',
      cursor: '',
      fields: ['id', 'timestamp'],
      sortBys: [{field: 'timestamp', kind: 'desc'}],
      aggregateCursor: '',
      aggregateFields: [
        {groupBy: 'invalid.attribute'},
        {groupBy: ''},
        new VisualizeFunction('sum(value,test_metric,distribution,none)'),
      ],
      aggregateSortBys: [
        {field: 'sum(value,test_metric,distribution,none)', kind: 'desc'},
      ],
    });
    let updatedQueryParams: ReadableQueryParams | undefined;

    render(
      <MetricToolbar
        traceMetric={{name: 'test_metric', type: 'distribution'}}
        queryLabel="A"
      />,
      {
        additionalWrapper: ({children}: {children: ReactNode}) => (
          <StatefulWrapper
            initialQueryParams={queryParams}
            onQueryParamsChange={nextQueryParams => {
              updatedQueryParams = nextQueryParams;
            }}
          >
            {children}
          </StatefulWrapper>
        ),
      }
    );

    await waitFor(() => {
      expect(updatedQueryParams?.groupBys).toEqual(['']);
    });
    expect(updatedQueryParams?.mode).toBe(Mode.AGGREGATE);
    expect(
      screen.queryByRole('button', {name: /invalid.attribute/})
    ).not.toBeInTheDocument();
    await waitFor(() => expect(cleanedValidateMock).toHaveBeenCalled());
    expect(screen.getByRole('button', {name: /Group by/})).toBeEnabled();
  });
});

describe('Filter', () => {
  let queryParams: ReadableQueryParams;

  beforeEach(() => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [],
    });
    queryParams = new ReadableQueryParams({
      extrapolate: true,
      mode: Mode.SAMPLES,
      query: '',
      cursor: '',
      fields: ['id', 'timestamp'],
      sortBys: [{field: 'timestamp', kind: 'desc'}],
      aggregateCursor: '',
      aggregateFields: [
        new VisualizeFunction('sum(value,test_metric,distribution,none)'),
      ],
      aggregateSortBys: [
        {field: 'sum(value,test_metric,distribution,none)', kind: 'desc'},
      ],
    });

    MockApiClient.addMockResponse({url: '/organizations/org-slug/events/', body: []});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/recent-searches/',
      body: [],
    });
  });

  it('disables the search bar while trace item attributes are loading', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [],
      asyncDelay: 50,
    });

    render(<Filter traceMetric={{name: 'pending_metric', type: 'distribution'}} />, {
      organization: OrganizationFixture({features: ['tracemetrics-enabled']}),
      additionalWrapper: ({children}: {children: ReactNode}) => (
        <Wrapper queryParams={queryParams}>{children}</Wrapper>
      ),
    });

    expect(screen.getByTestId('metrics-filter-search')).toHaveAttribute(
      'data-disabled',
      'true'
    );

    await waitFor(() => {
      expect(screen.getByTestId('metrics-filter-search')).toHaveAttribute(
        'data-disabled',
        'false'
      );
    });
  });

  it('disables the search bar when the trace metric filter is unavailable', () => {
    render(<Filter traceMetric={{name: '', type: 'distribution'}} />, {
      organization: OrganizationFixture({features: ['tracemetrics-enabled']}),
      additionalWrapper: ({children}: {children: ReactNode}) => (
        <Wrapper queryParams={queryParams}>{children}</Wrapper>
      ),
    });

    expect(screen.getByTestId('metrics-filter-search')).toHaveAttribute(
      'data-disabled',
      'true'
    );
  });

  it('passes validated filter keys to the search bar', async () => {
    queryParams = new ReadableQueryParams({
      extrapolate: true,
      mode: Mode.SAMPLES,
      query: 'custom.duration:>300 missing.key:value',
      cursor: '',
      fields: ['id', 'timestamp'],
      sortBys: [{field: 'timestamp', kind: 'desc'}],
      aggregateCursor: '',
      aggregateFields: [
        new VisualizeFunction('sum(value,test_metric,distribution,none)'),
      ],
      aggregateSortBys: [
        {field: 'sum(value,test_metric,distribution,none)', kind: 'desc'},
      ],
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/validate/',
      body: {
        dataset: [],
        environment: [],
        field: [],
        orderby: [],
        projects: [],
        query: {
          error: 'Unknown attribute',
          fields: [
            {attrType: 'number', error: null, name: 'custom.duration', valid: true},
            {
              attrType: null,
              error: 'Unknown attribute',
              name: 'missing.key',
              valid: false,
            },
          ],
          valid: false,
        },
        valid: false,
      },
      statusCode: 400,
      match: [
        MockApiClient.matchQuery({query: 'custom.duration:>300 missing.key:value'}),
      ],
    });

    render(<Filter traceMetric={{name: 'test_metric', type: 'distribution'}} />, {
      organization: OrganizationFixture({features: ['tracemetrics-enabled']}),
      additionalWrapper: ({children}: {children: ReactNode}) => (
        <Wrapper queryParams={queryParams}>{children}</Wrapper>
      ),
    });

    await waitFor(() => {
      expect(screen.getByTestId('metrics-filter-search')).toHaveAttribute(
        'data-number-attributes',
        expect.stringContaining('custom.duration')
      );
    });
    expect(screen.getByTestId('metrics-filter-search')).toHaveAttribute(
      'data-invalid-filter-keys',
      'missing.key'
    );
  });

  it('flags filter keys only other metrics report when validation accepts them', async () => {
    queryParams = new ReadableQueryParams({
      extrapolate: true,
      mode: Mode.SAMPLES,
      query:
        'mode:aggregate tags[stale.count,number]:>1 stale.list[*]:a tags[old.list[*],array]:b kept.list[*]:c environment:prod has:other.key trace:abc project.slug:backend sentry.sdk.name:x',
      cursor: '',
      fields: ['id', 'timestamp'],
      sortBys: [{field: 'timestamp', kind: 'desc'}],
      aggregateCursor: '',
      aggregateFields: [
        new VisualizeFunction('sum(value,test_metric,distribution,none)'),
      ],
      aggregateSortBys: [
        {field: 'sum(value,test_metric,distribution,none)', kind: 'desc'},
      ],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [
        {key: 'environment', name: 'environment', attributeType: 'string'},
        {key: 'mode', name: 'mode', attributeType: 'string'},
        {key: 'other.key', name: 'other.key', attributeType: 'string'},
        {key: 'stale.count', name: 'stale.count', attributeType: 'number'},
        {key: 'stale.list', name: 'stale.list', attributeType: 'array'},
        {key: 'tags[old.list,array]', name: 'old.list', attributeType: 'array'},
        {key: 'kept.list', name: 'kept.list', attributeType: 'array'},
      ],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [
        {key: 'environment', name: 'environment', attributeType: 'string'},
        {key: 'kept.list', name: 'kept.list', attributeType: 'array'},
      ],
      match: [(_url, options) => Boolean(options.query?.query)],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/validate/',
      body: {
        ...makeValidationBody([]),
        query: {
          error: null,
          fields: [
            {attrType: 'string', error: null, name: 'mode', valid: true},
            {attrType: 'string', error: null, name: 'environment', valid: true},
            {attrType: 'string', error: null, name: 'trace', valid: true},
            {attrType: 'string', error: null, name: 'project.slug', valid: true},
          ],
          valid: true,
        },
      },
    });

    render(<Filter traceMetric={{name: 'test_metric', type: 'distribution'}} />, {
      organization: OrganizationFixture({
        features: ['tracemetrics-enabled', 'trace-item-array-query-support'],
      }),
      additionalWrapper: ({children}: {children: ReactNode}) => (
        <Wrapper queryParams={queryParams}>{children}</Wrapper>
      ),
    });

    await waitFor(() => {
      expect(screen.getByTestId('metrics-filter-search')).toHaveAttribute(
        'data-invalid-filter-keys',
        'mode,tags[stale.count,number],stale.list,tags[old.list,array]'
      );
    });
  });

  it('does not flag filter keys when the search is not scoped to a metric', async () => {
    queryParams = new ReadableQueryParams({
      extrapolate: true,
      mode: Mode.SAMPLES,
      query: 'mode:aggregate',
      cursor: '',
      fields: ['id', 'timestamp'],
      sortBys: [{field: 'timestamp', kind: 'desc'}],
      aggregateCursor: '',
      aggregateFields: [new VisualizeEquation('equation|A + B')],
      aggregateSortBys: [],
    });

    render(
      <Filter
        traceMetric={{name: 'test_metric', type: 'distribution'}}
        skipTraceMetricFilter
        disableValidation
      />,
      {
        organization: OrganizationFixture({features: ['tracemetrics-enabled']}),
        additionalWrapper: ({children}: {children: ReactNode}) => (
          <Wrapper queryParams={queryParams}>{children}</Wrapper>
        ),
      }
    );

    await waitFor(() => {
      expect(screen.getByTestId('metrics-filter-search')).toHaveAttribute(
        'data-disabled',
        'false'
      );
    });
    expect(screen.getByTestId('metrics-filter-search')).toHaveAttribute(
      'data-invalid-filter-keys',
      ''
    );
  });

  it('surfaces array attributes when the array flag is enabled', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [
        {
          key: 'tags[error.messages,array]',
          name: 'error.messages',
          attributeType: 'array',
        },
      ],
    });

    render(<Filter traceMetric={{name: 'test_metric', type: 'distribution'}} />, {
      organization: OrganizationFixture({
        features: ['tracemetrics-enabled', 'trace-item-array-query-support'],
      }),
      additionalWrapper: ({children}: {children: ReactNode}) => (
        <Wrapper queryParams={queryParams}>{children}</Wrapper>
      ),
    });

    await waitFor(() => {
      expect(screen.getByTestId('metrics-filter-search')).toHaveAttribute(
        'data-array-attributes',
        expect.stringContaining('tags[error.messages,array]')
      );
    });
  });

  it('omits array attributes when the array flag is disabled', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [
        {
          key: 'tags[error.messages,array]',
          name: 'error.messages',
          attributeType: 'array',
        },
      ],
    });

    render(<Filter traceMetric={{name: 'test_metric', type: 'distribution'}} />, {
      organization: OrganizationFixture({features: ['tracemetrics-enabled']}),
      additionalWrapper: ({children}: {children: ReactNode}) => (
        <Wrapper queryParams={queryParams}>{children}</Wrapper>
      ),
    });

    await waitFor(() => {
      expect(screen.getByTestId('metrics-filter-search')).toHaveAttribute(
        'data-disabled',
        'false'
      );
    });
    expect(screen.getByTestId('metrics-filter-search')).toHaveAttribute(
      'data-array-attributes',
      ''
    );
  });
});
