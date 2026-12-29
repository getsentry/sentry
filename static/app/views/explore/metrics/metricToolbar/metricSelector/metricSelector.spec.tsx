import {Fragment} from 'react';
import type * as reactPacer from '@tanstack/react-pacer';
import {ThemeFixture} from 'sentry-fixture/theme';
import {
  createTraceMetricFixtures,
  initializeTraceMetricsTest,
} from 'sentry-fixture/tracemetrics';

import {
  act,
  cleanup,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {DEFAULT_DEBOUNCE_DURATION} from 'sentry/constants';
import {TraceMetricKnownFieldKey} from 'sentry/views/explore/metrics/types';
import {createTraceMetricFilter} from 'sentry/views/explore/metrics/utils';
import type {VirtualTraceMetric} from 'sentry/views/explore/metrics/virtualMetrics';

import {MetricSelector} from './metricSelector';

const SORTED_METRIC_NAMES = [
  'bar',
  'error_rate',
  'foo',
  'memory_usage',
  'request_count',
  'response_size',
];

const DEFAULT_TRACE_METRIC = {name: 'bar', type: 'distribution'};

describe('MetricSelector', () => {
  const {organization, project, setupPageFilters, setupEventsMock} =
    initializeTraceMetricsTest();

  beforeEach(() => {
    setupPageFilters();
    const {baseFixtures} = createTraceMetricFixtures(organization, project, new Date());

    setupEventsMock(baseFixtures, [
      MockApiClient.matchQuery({
        dataset: 'tracemetrics',
        referrer: 'api.explore.metric-options',
      }),
    ]);

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/`,
      method: 'GET',
      body: [
        {attributeType: 'string', key: 'device.name', name: 'device.name'},
        {attributeType: 'string', key: 'release', name: 'release'},
      ],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/`,
      method: 'GET',
      body: [
        {attributeType: 'string', key: 'device.name', name: 'device.name'},
        {attributeType: 'string', key: 'release', name: 'release'},
      ],
    });
  });

  afterEach(() => {
    jest.restoreAllMocks();
    MockApiClient.clearMockResponses();
  });

  describe('dropdown functionality', () => {
    it('renders trigger button showing metric name', () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });
      expect(screen.getByRole('button', {name: 'bar'})).toBeInTheDocument();
    });

    it('renders trigger button with None when traceMetric has no name', () => {
      render(<MetricSelector traceMetric={{name: '', type: ''}} onChange={jest.fn()} />, {
        organization,
      });
      expect(screen.getByRole('button', {name: 'None'})).toBeInTheDocument();
    });

    describe('loading state', () => {
      beforeEach(() => {
        // Replace mock with one that never resolves to keep loading state
        MockApiClient.clearMockResponses();
        MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/events/`,
          method: 'GET',
          body: new Promise(() => {}),
          match: [
            MockApiClient.matchQuery({
              dataset: 'tracemetrics',
              referrer: 'api.explore.metric-options',
            }),
          ],
        });
      });

      it('disables trigger button while loading when no metric is selected', () => {
        render(
          <MetricSelector traceMetric={{name: '', type: ''}} onChange={jest.fn()} />,
          {organization}
        );
        expect(screen.getByRole('button', {name: 'None'})).toHaveAttribute(
          'aria-disabled',
          'true'
        );
      });

      it('does not disable trigger button while loading when a metric is already selected', () => {
        render(
          <MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />,
          {organization}
        );
        expect(screen.getByRole('button', {name: 'bar'})).toBeEnabled();
      });
    });

    it('opens dropdown on click', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });
      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      expect(await screen.findByRole('listbox')).toBeInTheDocument();
    });

    it('renders the dropdown below sticky headers', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));

      const positionWrapper = (await screen.findByRole('listbox')).closest(
        '[style*="z-index"]'
      );
      expect(positionWrapper).toHaveStyle({zIndex: ThemeFixture().zIndex.dropdown});
    });

    it('renders a portaled dropdown above the widget builder', async () => {
      render(
        <MetricSelector
          usePortal
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={jest.fn()}
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));

      const positionWrapper = (await screen.findByRole('listbox')).closest(
        '[style*="z-index"]'
      );
      expect(positionWrapper).toHaveStyle({
        zIndex: ThemeFixture().zIndex.widgetBuilderDrawer + 1,
      });
    });

    it('opens dropdown when trigger receives ArrowDown', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });
      const trigger = screen.getByRole('button', {name: 'bar'});
      act(() => trigger.focus());

      await userEvent.keyboard('{ArrowDown}');

      expect(await screen.findByRole('listbox')).toBeInTheDocument();
    });

    it('closes on Escape', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });
      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await screen.findByRole('listbox');
      await waitFor(() => {
        expect(screen.getByRole('combobox')).toHaveFocus();
      });
      await userEvent.keyboard('{Escape}');
      await waitFor(() => {
        expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
      });
    });

    it('dismisses outside click without committing the current keyboard focus', async () => {
      const onChange = jest.fn();
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={onChange} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await screen.findByRole('option', {name: SORTED_METRIC_NAMES[1]!});
      await waitFor(() => {
        expect(screen.getByRole('combobox')).toHaveFocus();
      });
      await userEvent.keyboard('{ArrowDown}');
      await userEvent.keyboard('{ArrowDown}');
      await userEvent.click(document.body);

      await waitFor(() => {
        expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
      });

      expect(onChange).not.toHaveBeenCalled();
    });

    it('closes after selecting an option and calls onChange', async () => {
      const onChange = jest.fn();
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={onChange} />, {
        organization,
      });
      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.click(await screen.findByRole('option', {name: 'foo'}));
      await waitFor(() => {
        expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
      });
      expect(onChange).toHaveBeenCalledWith(expect.objectContaining({name: 'foo'}));
    });

    it('does not take focus back from a field focused right after closing', async () => {
      render(
        <Fragment>
          <MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />
          <input aria-label="Threshold" />
        </Fragment>,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      const option = await screen.findByRole('option', {name: 'foo'});

      let frames: FrameRequestCallback[] = [];
      jest.spyOn(window, 'requestAnimationFrame').mockImplementation(callback => {
        frames.push(callback);
        return 0;
      });
      const runFrame = () => {
        const callbacks = frames;
        frames = [];
        act(() => callbacks.forEach(callback => callback(0)));
      };

      await userEvent.click(option);
      runFrame();
      const threshold = screen.getByRole('textbox', {name: 'Threshold'});
      await userEvent.click(threshold);
      runFrame();
      expect(threshold).toHaveFocus();
    });

    it('selects the field option without synthesizing a metric', async () => {
      const onChange = jest.fn();
      const onSelectField = jest.fn();
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={onChange}
          fieldOption={{isSelected: false, onSelect: onSelectField}}
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.click(await screen.findByRole('option', {name: 'field'}));

      expect(onSelectField).toHaveBeenCalledTimes(1);
      expect(onChange).not.toHaveBeenCalled();
    });

    describe('empty state', () => {
      beforeEach(() => {
        setupEventsMock(
          [],
          [
            MockApiClient.matchQuery({
              dataset: 'tracemetrics',
              referrer: 'api.explore.metric-options',
            }),
          ]
        );
      });

      afterEach(() => {
        MockApiClient.clearMockResponses();
      });

      it('shows empty state when API returns no metrics', async () => {
        render(
          <MetricSelector traceMetric={{name: '', type: ''}} onChange={jest.fn()} />,
          {organization}
        );

        await userEvent.click(screen.getByRole('button', {name: 'None'}));

        expect(
          await screen.findByText('No application metrics found')
        ).toBeInTheDocument();
      });
    });

    it('focuses search input when dropdown opens', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      const searchInput = await screen.findByPlaceholderText(
        'Search application metrics\u2026'
      );

      await waitFor(() => {
        expect(searchInput).toHaveFocus();
      });
    });

    it('shows search input in open dropdown', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));

      expect(
        await screen.findByPlaceholderText('Search application metrics\u2026')
      ).toBeInTheDocument();
    });

    it('search input accepts typed text', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      const searchInput = await screen.findByPlaceholderText(
        'Search application metrics\u2026'
      );
      await userEvent.type(searchInput, 'foo');

      expect(searchInput).toHaveValue('foo');
    });

    it('clears search on close and reopens with empty search', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });

      const trigger = screen.getByRole('button', {name: 'bar'});
      await userEvent.click(trigger);

      const searchInput = await screen.findByPlaceholderText(
        'Search application metrics\u2026'
      );
      await userEvent.type(searchInput, 'foo');

      expect(searchInput).toHaveValue('foo');

      await userEvent.keyboard('{Escape}');
      await waitFor(() => {
        expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
      });

      await userEvent.click(trigger);
      expect(
        await screen.findByPlaceholderText('Search application metrics\u2026')
      ).toHaveValue('');
    });

    it('ArrowDown followed by Enter selects an option', async () => {
      const onChange = jest.fn();
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={onChange} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await screen.findByRole('option', {name: 'bar'});
      await waitFor(() => {
        expect(screen.getByRole('combobox')).toHaveFocus();
      });
      await userEvent.keyboard('{ArrowDown}');
      await userEvent.keyboard('{Enter}');

      expect(onChange).toHaveBeenCalledTimes(1);
    });

    it('ArrowDown from search keeps focus in input', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });
      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      const searchInput = await screen.findByPlaceholderText(
        'Search application metrics\u2026'
      );
      await waitFor(() => {
        expect(searchInput).toHaveFocus();
      });
      await userEvent.keyboard('{ArrowDown}');

      // DOM focus stays on search input; virtual focus moves to first option
      expect(searchInput).toHaveFocus();
    });

    it('ArrowDown twice selects second option with Enter', async () => {
      const onChange = jest.fn();
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={onChange} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await screen.findByRole('option', {name: SORTED_METRIC_NAMES[1]!});
      await waitFor(() => {
        expect(screen.getByRole('combobox')).toHaveFocus();
      });
      await userEvent.keyboard('{ArrowDown}');
      await userEvent.keyboard('{ArrowDown}');
      await userEvent.keyboard('{Enter}');

      expect(onChange).toHaveBeenCalledWith(
        expect.objectContaining({name: SORTED_METRIC_NAMES[1]})
      );
    });

    it('keeps keyboard selection valid when displayed options shrink', async () => {
      const onChange = jest.fn();
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={onChange} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await screen.findByRole('option', {name: SORTED_METRIC_NAMES.at(-1)!});
      await waitFor(() => {
        expect(screen.getByRole('combobox')).toHaveFocus();
      });

      // Move focus near the end of the list
      for (let i = 0; i < 5; i++) {
        await userEvent.keyboard('{ArrowDown}');
      }

      // Simulate search that narrows the list by re-mocking with fewer results
      MockApiClient.clearMockResponses();
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/trace-items/attributes/`,
        method: 'GET',
        body: [
          {attributeType: 'string', key: 'device.name', name: 'device.name'},
          {attributeType: 'string', key: 'release', name: 'release'},
        ],
      });
      setupEventsMock(
        createTraceMetricFixtures(organization, project, new Date()).baseFixtures.slice(
          0,
          2
        ),
        [
          MockApiClient.matchQuery({
            dataset: 'tracemetrics',
            referrer: 'api.explore.metric-options',
          }),
        ]
      );

      const searchInput = screen.getByPlaceholderText('Search application metrics\u2026');
      await userEvent.type(searchInput, 'b');

      // After list shrinks, keyboard selection should still pick a valid option.
      await waitFor(() => {
        expect(screen.getAllByRole('option').length).toBeLessThanOrEqual(2);
      });
      await userEvent.keyboard('{ArrowDown}');
      await userEvent.keyboard('{Enter}');
      expect(onChange).toHaveBeenCalledTimes(1);
    });
  });

  describe('metric-specific behavior', () => {
    it('places the selected metric first in the list', async () => {
      // 'foo' is not first alphabetically, but it should appear first when selected
      const traceMetric = {name: 'foo', type: 'distribution'};
      render(<MetricSelector traceMetric={traceMetric} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'foo'}));
      const options = await screen.findAllByRole('option');
      expect(options[0]).toHaveTextContent('foo');
    });

    it('renders list of metrics from API', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      for (const name of SORTED_METRIC_NAMES) {
        expect(await screen.findByRole('option', {name})).toBeInTheDocument();
      }
    });

    it('shows MetricTypeBadge for each option', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await screen.findByRole('listbox');

      expect((await screen.findAllByText('distribution')).length).toBeGreaterThan(0);
      expect(await screen.findByText('gauge')).toBeInTheDocument();
    });

    it('shows currently selected metric as aria-selected="true"', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));

      expect(await screen.findByRole('option', {name: 'bar'})).toHaveAttribute(
        'aria-selected',
        'true'
      );
    });

    it('deduplicates null and none units into a single option', async () => {
      MockApiClient.clearMockResponses();
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/`,
        method: 'GET',
        body: {
          data: [
            {
              [TraceMetricKnownFieldKey.METRIC_NAME]: 'lighthouse.cls',
              [TraceMetricKnownFieldKey.METRIC_TYPE]: 'distribution',
              [TraceMetricKnownFieldKey.METRIC_UNIT]: 'none',
              [`count(${TraceMetricKnownFieldKey.METRIC_NAME})`]: 1,
              [`max(${TraceMetricKnownFieldKey.TIMESTAMP_PRECISE})`]: 1736507580000000000,
            },
            {
              [TraceMetricKnownFieldKey.METRIC_NAME]: 'lighthouse.cls',
              [TraceMetricKnownFieldKey.METRIC_TYPE]: 'distribution',
              [TraceMetricKnownFieldKey.METRIC_UNIT]: null,
              [`count(${TraceMetricKnownFieldKey.METRIC_NAME})`]: 1,
              [`max(${TraceMetricKnownFieldKey.TIMESTAMP_PRECISE})`]: 1736507580000000000,
            },
          ],
          meta: {fields: {}, units: {}, dataScanned: 'full'},
        },
        match: [
          MockApiClient.matchQuery({
            dataset: 'tracemetrics',
            referrer: 'api.explore.metric-options',
          }),
        ],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/trace-items/attributes/`,
        method: 'GET',
        body: [{attributeType: 'string', key: 'release', name: 'release'}],
      });

      render(
        <MetricSelector
          traceMetric={{name: 'lighthouse.cls', type: 'distribution', unit: 'none'}}
          onChange={jest.fn()}
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'lighthouse.cls'}));

      const options = await screen.findAllByRole('option', {name: 'lighthouse.cls'});

      expect(options).toHaveLength(1);
    });

    it('shows unselected metrics as aria-selected="false"', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));

      expect(await screen.findByRole('option', {name: 'foo'})).toHaveAttribute(
        'aria-selected',
        'false'
      );
    });

    it('auto-selects first metric when traceMetric has no name', async () => {
      const onChange = jest.fn();

      render(<MetricSelector traceMetric={{name: '', type: ''}} onChange={onChange} />, {
        organization,
      });

      await waitFor(() => {
        expect(onChange).toHaveBeenCalledWith(
          expect.objectContaining({name: SORTED_METRIC_NAMES[0]})
        );
      });
    });

    it('skips options the caller excludes when auto-selecting', async () => {
      const onChange = jest.fn();

      render(
        <MetricSelector
          traceMetric={{name: '', type: ''}}
          onChange={onChange}
          skipDefaultOption={option => option.metricName === SORTED_METRIC_NAMES[0]}
        />,
        {organization}
      );

      await waitFor(() => {
        expect(onChange).toHaveBeenCalledWith(
          expect.objectContaining({name: SORTED_METRIC_NAMES[1]})
        );
      });
    });

    it('shows unit badges', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await screen.findByRole('listbox');

      expect((await screen.findAllByText('millisecond')).length).toBeGreaterThan(0);
    });

    it('does not show a unit badge when the metric unit is none', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));

      const requestCountOption = await screen.findByRole('option', {
        name: 'request_count',
      });

      expect(within(requestCountOption).queryByText('none')).not.toBeInTheDocument();
    });

    it('renders side panel', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.hover(await screen.findByRole('option', {name: 'bar'}));

      expect(await screen.findByText('Type')).toBeInTheDocument();
      expect(await screen.findByText('Last seen')).toBeInTheDocument();
      expect(await screen.findByText('Times seen')).toBeInTheDocument();
    });

    it('does not render the side panel when hovering the field option', async () => {
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={jest.fn()}
          fieldOption={{isSelected: false, onSelect: jest.fn()}}
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.hover(await screen.findByRole('option', {name: 'field'}));

      expect(screen.queryByText('Type')).not.toBeInTheDocument();
      expect(screen.queryByText('Last seen')).not.toBeInTheDocument();
      expect(screen.queryByText('Times seen')).not.toBeInTheDocument();
    });

    it('side panel defaults to current metric when no option is hovered', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await screen.findByRole('listbox');

      expect(await screen.findByText('Type')).toBeInTheDocument();
      expect((await screen.findAllByText('bar')).length).toBeGreaterThan(0);
    });

    it('renders the side panel when hovering a metric without a selected metric', async () => {
      render(<MetricSelector traceMetric={{name: '', type: ''}} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(await screen.findByRole('button', {name: 'None'}));
      await userEvent.hover(await screen.findByRole('option', {name: 'bar'}));

      expect(await screen.findByText('Type')).toBeInTheDocument();
      expect(await screen.findByText('Last seen')).toBeInTheDocument();
      expect(await screen.findByText('Times seen')).toBeInTheDocument();
    });

    it('renders the side panel when hovering a metric with field selected', async () => {
      render(
        <MetricSelector
          traceMetric={{name: '', type: ''}}
          onChange={jest.fn()}
          fieldOption={{isSelected: true, onSelect: jest.fn()}}
        />,
        {organization}
      );

      await userEvent.click(await screen.findByRole('button', {name: 'field'}));
      await userEvent.hover(await screen.findByRole('option', {name: 'bar'}));

      expect(await screen.findByText('Type')).toBeInTheDocument();
      expect(await screen.findByText('Last seen')).toBeInTheDocument();
      expect(await screen.findByText('Times seen')).toBeInTheDocument();
    });

    it('shows attributes section in side panel', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await screen.findByRole('listbox');

      expect(await screen.findByText('device.name')).toBeInTheDocument();
      expect(await screen.findByText('release')).toBeInTheDocument();
    });

    it('side panel updates when hovering over a different metric option', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.hover(await screen.findByRole('option', {name: 'foo'}));

      await waitFor(() => {
        expect(screen.getAllByText('foo').length).toBeGreaterThanOrEqual(2);
      });
    });
  });

  describe('virtual metrics', () => {
    const SCORE_METRIC: VirtualTraceMetric = {
      name: 'foo.score',
      type: 'distribution',
      unit: 'ratio',
      source: {name: 'foo', type: 'distribution', unit: null},
      attribute: 'tags[score,number]',
    };

    function mockStoredMetrics(
      metrics: Array<{name: string; unit?: string}>,
      match: Parameters<typeof MockApiClient.addMockResponse>[0]['match'] = []
    ) {
      return MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/`,
        method: 'GET',
        body: {
          data: metrics.map(metric => ({
            [TraceMetricKnownFieldKey.METRIC_NAME]: metric.name,
            [TraceMetricKnownFieldKey.METRIC_TYPE]: 'distribution',
            [TraceMetricKnownFieldKey.METRIC_UNIT]: metric.unit ?? null,
            [`count(${TraceMetricKnownFieldKey.METRIC_NAME})`]: 3,
            [`max(${TraceMetricKnownFieldKey.TIMESTAMP_PRECISE})`]: 1736507580000000000,
          })),
          meta: {fields: {}, units: {}, dataScanned: 'full'},
        },
        match: [
          MockApiClient.matchQuery({referrer: 'api.explore.metric-options'}),
          ...match,
        ],
      });
    }

    it('lists a virtual metric right after its stored metric', async () => {
      mockStoredMetrics([{name: 'bar'}, {name: 'foo'}, {name: 'zed'}]);
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={jest.fn()}
          virtualMetrics={[SCORE_METRIC]}
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      const options = await screen.findAllByRole('option');

      expect(options).toHaveLength(4);
      expect(options[1]).toHaveTextContent('foo');
      expect(options[1]).not.toHaveTextContent('foo.score');
      expect(options[2]).toHaveTextContent('foo.score');
      expect(options[2]).toHaveTextContent('ratio');
    });

    it('does not list a virtual metric whose stored metric is missing', async () => {
      mockStoredMetrics([{name: 'bar'}]);
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={jest.fn()}
          virtualMetrics={[SCORE_METRIC]}
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await screen.findByRole('listbox');

      expect(screen.queryByRole('option', {name: 'foo.score'})).not.toBeInTheDocument();
    });

    it('replaces a stored metric of the same name', async () => {
      mockStoredMetrics([
        {name: 'bar'},
        {name: 'foo'},
        {name: 'foo.score', unit: 'ratio'},
      ]);
      const onChange = jest.fn();
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={onChange}
          virtualMetrics={[SCORE_METRIC]}
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      const scoreOptions = await screen.findAllByRole('option', {name: 'foo.score'});
      expect(scoreOptions).toHaveLength(1);

      await userEvent.click(scoreOptions[0]!);
      expect(onChange).toHaveBeenCalledWith({
        name: 'foo.score',
        type: 'distribution',
        unit: 'ratio',
      });
    });

    it('looks up attributes on the stored metric', async () => {
      mockStoredMetrics([{name: 'bar'}, {name: 'foo'}]);
      const attributesMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/trace-items/attributes/`,
        method: 'GET',
        body: [],
      });
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={jest.fn()}
          virtualMetrics={[SCORE_METRIC]}
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.hover(await screen.findByRole('option', {name: 'foo.score'}));

      await waitFor(() => {
        expect(attributesMock).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            query: expect.objectContaining({
              query: createTraceMetricFilter({name: 'foo', type: 'distribution'}),
            }),
          })
        );
      });
    });

    it('checks a selected virtual metric for recent data by its stored metric', async () => {
      const storedLookup = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/`,
        body: {
          data: [
            {
              [TraceMetricKnownFieldKey.METRIC_NAME]: 'foo',
              [TraceMetricKnownFieldKey.METRIC_TYPE]: 'distribution',
              [`count(${TraceMetricKnownFieldKey.METRIC_NAME})`]: 1,
            },
          ],
        },
        match: [
          MockApiClient.matchQuery({
            query: '!metric.type:[histogram,exemplar] metric.name:foo',
          }),
        ],
      });
      const virtualNameLookup = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/`,
        body: {data: []},
        match: [
          MockApiClient.matchQuery({
            query: '!metric.type:[histogram,exemplar] metric.name:foo.score',
          }),
        ],
      });
      render(
        <MetricSelector
          traceMetric={{name: 'foo.score', type: 'distribution', unit: 'ratio'}}
          onChange={jest.fn()}
          allowFreeformMetric
          virtualMetrics={[SCORE_METRIC]}
        />,
        {organization}
      );

      await waitFor(() => expect(storedLookup).toHaveBeenCalled());
      await act(() => Promise.resolve());
      const trigger = screen.getByRole('button', {name: /foo\.score/});
      expect(within(trigger).queryByText('No recent data')).not.toBeInTheDocument();
      expect(virtualNameLookup).not.toHaveBeenCalled();
    });

    it('does not offer a virtual metric name as freeform, even when virtual metrics are not listed', async () => {
      const searchMock = mockStoredMetrics([{name: 'bar'}]);
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={jest.fn()}
          allowFreeformMetric
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.click(
        await screen.findByPlaceholderText('Search application metrics\u2026')
      );
      await userEvent.paste('Browser.Web_Vital.LCP.Score');
      // Wait for the search for the full name, after which a freeform row would show.
      await waitFor(() => {
        expect(searchMock).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            query: expect.objectContaining({
              query: expect.stringContaining('Browser.Web_Vital.LCP.Score'),
            }),
          })
        );
      });
      await screen.findByRole('option', {name: 'bar'});
      expect(screen.queryByText(/Use freeform metric/)).not.toBeInTheDocument();
    });
  });

  describe('freeform metrics', () => {
    it('adds a freeform metric after choosing its metric type and unit', async () => {
      const onChange = jest.fn();
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={onChange}
          allowFreeformMetric
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.click(
        await screen.findByPlaceholderText('Search application metrics\u2026')
      );
      await userEvent.paste('checkout.latency');
      // The option is named by the typed metric name and labelled as an add.
      const freeformOption = await screen.findByRole('option', {
        name: 'checkout.latency',
      });
      expect(freeformOption).toHaveTextContent('Use freeform metric "checkout.latency"');
      expect(within(freeformOption).queryByText('New')).not.toBeInTheDocument();
      await userEvent.click(freeformOption);

      // The second step asks for a metric type before anything is selected.
      expect(onChange).not.toHaveBeenCalled();
      expect(screen.getByText(/Choose a metric type for/)).toBeInTheDocument();
      expect(screen.getByRole('option', {name: /Counter/})).toBeInTheDocument();
      expect(screen.getByRole('option', {name: /Gauge/})).toBeInTheDocument();

      await userEvent.click(screen.getByRole('option', {name: /Distribution/}));

      // The third step asks for the unit the app will send the metric with.
      expect(onChange).not.toHaveBeenCalled();
      expect(screen.getByText(/Choose a unit for/)).toBeInTheDocument();
      expect(screen.getByRole('option', {name: 'none'})).toBeInTheDocument();
      await userEvent.type(screen.getByPlaceholderText('Search units\u2026'), 'milli');
      await userEvent.click(screen.getByRole('option', {name: 'millisecond'}));

      expect(onChange).toHaveBeenCalledWith({
        name: 'checkout.latency',
        type: 'distribution',
        unit: 'millisecond',
      });
    });

    it('goes back a step on Backspace in an empty search', async () => {
      const onChange = jest.fn();
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={onChange}
          allowFreeformMetric
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.click(
        await screen.findByPlaceholderText('Search application metrics…')
      );
      await userEvent.paste('checkout.latency');
      await userEvent.click(
        await screen.findByRole('option', {name: 'checkout.latency'})
      );
      await userEvent.click(screen.getByRole('option', {name: /Gauge/}));
      expect(screen.getByText(/Choose a unit for/)).toBeInTheDocument();

      // Backspace with text in the search only deletes text.
      const unitSearch = screen.getByPlaceholderText('Search units…');
      await userEvent.type(unitSearch, 'm');
      await userEvent.keyboard('{Backspace}');
      expect(unitSearch).toHaveValue('');
      expect(screen.getByText(/Choose a unit for/)).toBeInTheDocument();

      // Unit step → metric type step, to fix the wrong type.
      await userEvent.keyboard('{Backspace}');
      expect(screen.getByText(/Choose a metric type for/)).toBeInTheDocument();
      await userEvent.click(screen.getByRole('option', {name: /Distribution/}));
      expect(screen.getByText(/Choose a unit for/)).toBeInTheDocument();

      // Unit step → metric type step → search, with the typed name restored.
      await userEvent.click(screen.getByPlaceholderText('Search units…'));
      await userEvent.keyboard('{Backspace}');
      await userEvent.keyboard('{Backspace}');
      expect(screen.getByPlaceholderText('Search application metrics…')).toHaveValue(
        'checkout.latency'
      );
      expect(
        await screen.findByRole('option', {name: 'checkout.latency'})
      ).toBeInTheDocument();
      expect(onChange).not.toHaveBeenCalled();
    });

    it.each(['checkout-latency', 'checkout latency', 'checkout/latency'])(
      'shows an invalid name message instead of a freeform option for %s',
      async name => {
        const onChange = jest.fn();
        render(
          <MetricSelector
            traceMetric={DEFAULT_TRACE_METRIC}
            onChange={onChange}
            allowFreeformMetric
          />,
          {organization}
        );

        await userEvent.click(screen.getByRole('button', {name: 'bar'}));
        const search = await screen.findByPlaceholderText(
          'Search application metrics\u2026'
        );
        await userEvent.click(search);
        await userEvent.paste(name);

        const invalidOption = await screen.findByRole('option', {
          name: 'Invalid metric name: use only letters, numbers, _ and .',
        });
        expect(invalidOption).not.toHaveTextContent(name);
        expect(invalidOption).toHaveAttribute('aria-disabled', 'true');
        expect(screen.queryByText(/Use freeform metric/)).not.toBeInTheDocument();

        await userEvent.click(invalidOption, {pointerEventsCheck: 0});
        expect(screen.queryByText(/Choose a metric type for/)).not.toBeInTheDocument();
        expect(onChange).not.toHaveBeenCalled();
      }
    );

    it('adds a freeform metric using only the keyboard', async () => {
      const onChange = jest.fn();
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={onChange}
          allowFreeformMetric
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.type(
        await screen.findByPlaceholderText('Search application metrics…'),
        'checkout.latency'
      );
      // The freeform row is first in the list.
      await screen.findByRole('option', {name: 'checkout.latency'});
      await userEvent.keyboard('{ArrowDown}{Enter}');

      expect(screen.getByText(/Choose a metric type for/)).toBeInTheDocument();
      await userEvent.type(screen.getByPlaceholderText('Search metric types…'), 'dist');
      await userEvent.keyboard('{ArrowDown}{Enter}');

      expect(screen.getByText(/Choose a unit for/)).toBeInTheDocument();
      await userEvent.type(screen.getByPlaceholderText('Search units…'), 'milli');
      await userEvent.keyboard('{ArrowDown}{Enter}');

      expect(onChange).toHaveBeenCalledWith({
        name: 'checkout.latency',
        type: 'distribution',
        unit: 'millisecond',
      });
    });

    it('picks the only match on Enter in the type and unit steps', async () => {
      const onChange = jest.fn();
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={onChange}
          allowFreeformMetric
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.click(
        await screen.findByPlaceholderText('Search application metrics\u2026')
      );
      await userEvent.paste('checkout.latency');
      await userEvent.click(
        await screen.findByRole('option', {name: 'checkout.latency'})
      );

      await userEvent.type(
        screen.getByPlaceholderText('Search metric types\u2026'),
        'gauge'
      );
      await userEvent.keyboard('{Enter}');
      expect(screen.getByText(/Choose a unit for/)).toBeInTheDocument();

      // With several matches, Enter keeps the step open.
      const unitSearch = screen.getByPlaceholderText('Search units\u2026');
      await userEvent.type(unitSearch, 'second');
      await userEvent.keyboard('{Enter}');
      expect(screen.getByText(/Choose a unit for/)).toBeInTheDocument();
      expect(onChange).not.toHaveBeenCalled();

      await userEvent.clear(unitSearch);
      await userEvent.type(unitSearch, 'milli');
      await userEvent.keyboard('{Enter}');
      expect(onChange).toHaveBeenCalledWith({
        name: 'checkout.latency',
        type: 'gauge',
        unit: 'millisecond',
      });
    });

    it('does not step back when Backspace is held to clear the search', async () => {
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={jest.fn()}
          allowFreeformMetric
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.click(
        await screen.findByPlaceholderText('Search application metrics\u2026')
      );
      await userEvent.paste('checkout.latency');
      await userEvent.click(
        await screen.findByRole('option', {name: 'checkout.latency'})
      );
      await userEvent.click(screen.getByRole('option', {name: /Gauge/}));

      const unitSearch = screen.getByPlaceholderText('Search units\u2026');
      await userEvent.type(unitSearch, 'mi');
      await userEvent.keyboard('{Backspace>6}');
      expect(unitSearch).toHaveValue('');
      expect(screen.getByText(/Choose a unit for/)).toBeInTheDocument();
    });

    it('does not auto-select a metric found only by its exact name', async () => {
      setupEventsMock(
        [],
        [
          MockApiClient.matchQuery({
            dataset: 'tracemetrics',
            referrer: 'api.explore.metric-options',
          }),
        ]
      );
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/`,
        body: {
          data: [
            {
              'metric.name': 'cart',
              'metric.type': 'counter',
              'metric.unit': 'none',
              'count(metric.name)': 1,
            },
          ],
        },
        match: [
          MockApiClient.matchQuery({
            query: '!metric.type:[histogram,exemplar] metric.name:cart',
          }),
        ],
      });
      const onChange = jest.fn();
      render(
        <MetricSelector
          traceMetric={{name: '', type: ''}}
          onChange={onChange}
          allowFreeformMetric
        />,
        {organization}
      );

      await userEvent.click(await screen.findByRole('button', {name: 'None'}));
      await userEvent.type(
        await screen.findByPlaceholderText('Search application metrics\u2026'),
        'cart'
      );
      expect(await screen.findByRole('option', {name: /cart/})).toBeInTheDocument();
      expect(onChange).not.toHaveBeenCalled();
    });

    it('shows the count from the page time range for a metric in both lookups', async () => {
      const row = {
        'metric.name': 'checkout',
        'metric.type': 'counter',
        'metric.unit': 'none',
      };
      // Added in this order, the exact-name mock wins for its query and the
      // search mock answers every other metric-options request.
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/`,
        body: {data: [{...row, 'count(metric.name)': 7}]},
        match: [MockApiClient.matchQuery({referrer: 'api.explore.metric-options'})],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/`,
        body: {data: [{...row, 'count(metric.name)': 30000}]},
        match: [
          MockApiClient.matchQuery({
            query: '!metric.type:[histogram,exemplar] metric.name:checkout',
          }),
        ],
      });
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={jest.fn()}
          allowFreeformMetric
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.click(
        await screen.findByPlaceholderText('Search application metrics\u2026')
      );
      await userEvent.paste('checkout');
      await userEvent.hover(await screen.findByRole('option', {name: 'checkout'}));
      expect(await screen.findByText('7')).toBeInTheDocument();
      expect(screen.queryByText('30,000')).not.toBeInTheDocument();
    });

    it('goes back a step on Escape, then closes from the metric search', async () => {
      const onChange = jest.fn();
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={onChange}
          allowFreeformMetric
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      const search = await screen.findByPlaceholderText('Search application metrics…');
      await userEvent.click(search);
      await userEvent.paste('checkout.latency');
      await userEvent.click(
        await screen.findByRole('option', {name: 'checkout.latency'})
      );
      await userEvent.click(screen.getByRole('option', {name: /Gauge/}));
      await userEvent.keyboard('milli');

      // Steps back even with text in the search
      await userEvent.keyboard('{Escape}');
      expect(screen.getByText(/Choose a metric type for/)).toBeInTheDocument();
      expect(screen.getByPlaceholderText('Search metric types…')).toHaveValue('');

      await userEvent.keyboard('{Escape}');
      expect(screen.getByPlaceholderText('Search application metrics…')).toHaveValue(
        'checkout.latency'
      );
      expect(screen.getByRole('listbox')).toBeInTheDocument();

      await userEvent.keyboard('{Escape}');
      await waitFor(() => {
        expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
      });
      expect(onChange).not.toHaveBeenCalledWith(
        expect.objectContaining({name: 'checkout.latency'})
      );
    });

    it('starts over from the metric search when reopened after closing', async () => {
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={jest.fn()}
          allowFreeformMetric
        />,
        {organization}
      );

      const trigger = screen.getByRole('button', {name: 'bar'});
      await userEvent.click(trigger);
      await userEvent.click(
        await screen.findByPlaceholderText('Search application metrics…')
      );
      await userEvent.paste('checkout.latency');
      await userEvent.click(
        await screen.findByRole('option', {name: 'checkout.latency'})
      );
      await userEvent.click(screen.getByRole('option', {name: /Gauge/}));
      expect(screen.getByText(/Choose a unit for/)).toBeInTheDocument();

      await userEvent.click(document.body);
      await waitFor(() => {
        expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
      });

      await userEvent.click(trigger);
      expect(
        await screen.findByPlaceholderText('Search application metrics…')
      ).toHaveValue('');
      expect(screen.queryByText(/Choose a unit for/)).not.toBeInTheDocument();
      expect(screen.queryByText(/Choose a metric type for/)).not.toBeInTheDocument();
    });

    it('marks a selected metric with no data as having no recent data, keeping its badges', async () => {
      render(
        <MetricSelector
          traceMetric={{name: 'checkout.latency', type: 'counter', unit: 'millisecond'}}
          onChange={jest.fn()}
          allowFreeformMetric
        />,
        {organization}
      );

      const trigger = screen.getByRole('button', {name: /checkout\.latency/});
      expect(await within(trigger).findByText('No recent data')).toBeInTheDocument();

      await userEvent.click(trigger);
      const option = await screen.findByRole('option', {name: /checkout\.latency/});
      expect(within(option).getByText('No recent data')).toBeInTheDocument();
      expect(within(option).getByText('counter')).toBeInTheDocument();
      expect(within(option).getByText('millisecond')).toBeInTheDocument();
    });

    it('recreates the selected freeform metric with a new type and unit when its exact name is typed', async () => {
      const onChange = jest.fn();
      render(
        <MetricSelector
          traceMetric={{name: 'checkout.latency', type: 'counter', unit: 'millisecond'}}
          onChange={onChange}
          allowFreeformMetric
        />,
        {organization}
      );

      const trigger = screen.getByRole('button', {name: /checkout\.latency/});
      expect(await within(trigger).findByText('No recent data')).toBeInTheDocument();
      await userEvent.click(trigger);
      const search = await screen.findByPlaceholderText(
        'Search application metrics\u2026'
      );

      // A partial name doesn't offer to recreate it.
      await userEvent.click(search);
      await userEvent.paste('checkout');
      await screen.findByRole('option', {name: /checkout\.latency/});
      expect(screen.queryByText(/Recreate freeform metric/)).not.toBeInTheDocument();

      await userEvent.paste('.latency');
      const recreateOption = await screen.findByRole('option', {
        name: 'Recreate freeform metric checkout.latency',
      });
      expect(screen.queryByText(/Use freeform metric/)).not.toBeInTheDocument();
      await userEvent.click(recreateOption);

      expect(screen.getByText(/Choose a metric type for/)).toBeInTheDocument();
      await userEvent.click(screen.getByRole('option', {name: /Gauge/}));
      expect(screen.getByText(/Choose a unit for/)).toBeInTheDocument();
      await userEvent.click(screen.getByRole('option', {name: 'second'}));

      expect(onChange).toHaveBeenCalledWith({
        name: 'checkout.latency',
        type: 'gauge',
        unit: 'second',
      });
    });

    it('does not offer to recreate a selected metric that has data', async () => {
      render(
        <MetricSelector
          traceMetric={{name: 'bar', type: 'distribution', unit: 'millisecond'}}
          onChange={jest.fn()}
          allowFreeformMetric
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.type(
        await screen.findByPlaceholderText('Search application metrics\u2026'),
        'bar'
      );
      await screen.findByRole('option', {name: 'bar'});
      expect(screen.queryByText(/Recreate freeform metric/)).not.toBeInTheDocument();
    });

    it('lists an existing metric that is missing from the search results, ignoring case', async () => {
      // Search results match substrings and are capped, so only the exact-name
      // lookup, which ignores case, finds this metric.
      const exactNameMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/`,
        body: {
          data: [
            {
              'metric.name': 'checkout.latency',
              'metric.type': 'counter',
              'metric.unit': 'none',
              'count(metric.name)': 1,
            },
          ],
        },
        match: [
          MockApiClient.matchQuery({
            query: '!metric.type:[histogram,exemplar] metric.name:Checkout.Latency',
            caseInsensitive: '1',
          }),
        ],
      });
      const onChange = jest.fn();
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={onChange}
          allowFreeformMetric
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.click(
        await screen.findByPlaceholderText('Search application metrics\u2026')
      );
      await userEvent.paste('Checkout.Latency');
      await waitFor(() => expect(exactNameMock).toHaveBeenCalled());
      const option = await screen.findByRole('option', {name: /checkout\.latency/});
      expect(screen.queryByText(/Use freeform metric/)).not.toBeInTheDocument();

      await userEvent.click(option);
      expect(onChange).toHaveBeenCalledWith(
        expect.objectContaining({name: 'checkout.latency', type: 'counter'})
      );
    });

    it('checks for the selected metric by exact name over the last 30 days', async () => {
      const exactNameMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/`,
        body: {data: []},
        match: [
          MockApiClient.matchQuery({
            query: '!metric.type:[histogram,exemplar] metric.name:checkout.latency',
          }),
        ],
      });
      render(
        <MetricSelector
          traceMetric={{name: 'checkout.latency', type: 'counter', unit: 'millisecond'}}
          onChange={jest.fn()}
          allowFreeformMetric
        />,
        {organization}
      );

      await waitFor(() => {
        expect(exactNameMock).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/events/`,
          expect.objectContaining({
            query: expect.objectContaining({
              query: '!metric.type:[histogram,exemplar] metric.name:checkout.latency',
              statsPeriod: '30d',
            }),
          })
        );
      });
      const [, request] = exactNameMock.mock.calls[0];
      expect(request.query.caseInsensitive).toBeUndefined();
    });

    it.each([
      {
        sentType: 'gauge',
        sentUnit: 'millisecond',
        unit: 'millisecond',
        hasNoRecentData: true,
      },
      {
        sentType: 'counter',
        sentUnit: 'millisecond',
        unit: 'millisecond',
        hasNoRecentData: false,
      },
      {
        sentType: 'counter',
        sentUnit: 'second',
        unit: 'millisecond',
        hasNoRecentData: true,
      },
      // `none` also matches metrics sent without a unit
      {sentType: 'counter', sentUnit: null, unit: 'none', hasNoRecentData: false},
      {sentType: 'counter', sentUnit: 'none', unit: undefined, hasNoRecentData: false},
      {sentType: 'counter', sentUnit: 'millisecond', unit: 'none', hasNoRecentData: true},
    ])(
      'marks no recent data by name, type and unit (sent as $sentType in $sentUnit, selected in $unit)',
      async ({sentType, sentUnit, unit, hasNoRecentData}) => {
        const exactNameMock = MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/events/`,
          body: {
            data: [
              {
                'metric.name': 'checkout.latency',
                'metric.type': sentType,
                'metric.unit': sentUnit,
                'count(metric.name)': 1,
              },
            ],
          },
          match: [
            MockApiClient.matchQuery({
              query: '!metric.type:[histogram,exemplar] metric.name:checkout.latency',
            }),
          ],
        });
        render(
          <MetricSelector
            traceMetric={{name: 'checkout.latency', type: 'counter', unit}}
            onChange={jest.fn()}
            allowFreeformMetric
          />,
          {organization}
        );

        const trigger = screen.getByRole('button', {name: /checkout\.latency/});
        await waitFor(() => expect(exactNameMock).toHaveBeenCalled());
        if (hasNoRecentData) {
          expect(await within(trigger).findByText('No recent data')).toBeInTheDocument();
        } else {
          // Let the lookup's response render before checking for the tag.
          await waitFor(() => expect(exactNameMock).toHaveBeenCalledTimes(1));
          await act(() => Promise.resolve());
          expect(within(trigger).queryByText('No recent data')).not.toBeInTheDocument();
        }
      }
    );

    describe('with the real search debounce', () => {
      afterEach(() => {
        try {
          cleanup();
          act(() => {
            jest.runOnlyPendingTimers();
          });
        } finally {
          jest.useRealTimers();
        }
      });

      it('does not search for metrics after leaving the type or unit step', async () => {
        // The test setup makes debounced values update at once, which would hide a
        // search for the step's text that's still pending when the step is left.
        const {useDebouncedValue} = jest.requireActual<typeof reactPacer>(
          '@tanstack/react-pacer'
        );
        // Spy on the mocked module itself: `import * as` would only get a copy of it.
        jest
          .spyOn(
            jest.requireMock<typeof reactPacer>('@tanstack/react-pacer'),
            'useDebouncedValue'
          )
          .mockImplementation(useDebouncedValue);
        // Fake timers let the test step past the debounce instead of waiting it out.
        jest.useFakeTimers({doNotFake: ['Date']});
        const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
        const waitForDebounce = () =>
          act(() => jest.advanceTimersByTimeAsync(DEFAULT_DEBOUNCE_DURATION * 2));
        const eventsMock = MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/events/`,
          body: {data: []},
        });
        const onChange = jest.fn();
        render(
          <MetricSelector
            traceMetric={DEFAULT_TRACE_METRIC}
            onChange={onChange}
            allowFreeformMetric
          />,
          {organization}
        );

        await user.click(screen.getByRole('button', {name: 'bar'}));
        await user.click(
          await screen.findByPlaceholderText('Search application metrics\u2026')
        );
        await user.paste('checkout.latency');
        await user.click(await screen.findByRole('option', {name: 'checkout.latency'}));

        await user.type(screen.getByPlaceholderText('Search metric types\u2026'), 'gau');
        await waitForDebounce();
        await user.keyboard('{Escape}');
        // Back on the metric search, which still holds the typed name
        expect(
          screen.getByPlaceholderText('Search application metrics\u2026')
        ).toHaveValue('checkout.latency');
        await waitForDebounce();

        await user.click(await screen.findByRole('option', {name: 'checkout.latency'}));
        await user.click(screen.getByRole('option', {name: /Distribution/}));
        await user.type(screen.getByPlaceholderText('Search units\u2026'), 'milli');
        await waitForDebounce();
        await user.click(screen.getByRole('option', {name: 'millisecond'}));
        await waitForDebounce();

        expect(onChange).toHaveBeenCalledWith({
          name: 'checkout.latency',
          type: 'distribution',
          unit: 'millisecond',
        });
        const searches = eventsMock.mock.calls.map(([, request]) =>
          String(request.query.query)
        );
        expect(searches.filter(query => /gau|milli/.test(query))).toEqual([]);
      });
    });

    it('disables freeform metric types that getDisabledOptionReason rejects', async () => {
      const onChange = jest.fn();
      render(
        <MetricSelector
          traceMetric={DEFAULT_TRACE_METRIC}
          onChange={onChange}
          allowFreeformMetric
          getDisabledOptionReason={option =>
            option.metricType === 'distribution'
              ? undefined
              : 'Heatmaps can only visualize distribution metrics.'
          }
        />,
        {organization}
      );

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.click(
        await screen.findByPlaceholderText('Search application metrics…')
      );
      await userEvent.paste('checkout.latency');
      await userEvent.click(
        await screen.findByRole('option', {name: 'checkout.latency'})
      );

      expect(screen.getByRole('option', {name: /Counter/})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
      expect(screen.getByRole('option', {name: /Gauge/})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
      expect(screen.getByRole('option', {name: /Distribution/})).not.toHaveAttribute(
        'aria-disabled',
        'true'
      );

      // Picking a disabled type does nothing.
      await userEvent.click(screen.getByRole('option', {name: /Counter/}));
      expect(screen.getByText(/Choose a metric type for/)).toBeInTheDocument();
      expect(onChange).not.toHaveBeenCalled();
    });

    it('does not offer a freeform metric unless allowFreeformMetric is set', async () => {
      render(<MetricSelector traceMetric={DEFAULT_TRACE_METRIC} onChange={jest.fn()} />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'bar'}));
      await userEvent.click(
        await screen.findByPlaceholderText('Search application metrics\u2026')
      );
      await userEvent.paste('checkout.latency');

      await screen.findByRole('listbox');
      expect(
        screen.queryByRole('option', {name: 'checkout.latency'})
      ).not.toBeInTheDocument();
      expect(screen.queryByText(/Use freeform metric/)).not.toBeInTheDocument();
    });
  });
});
