import {OrganizationFixture} from 'sentry-fixture/organization';
import {OutcomeRowFixture} from 'sentry-fixture/outcomeRow';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import type {Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {markLowConfidence} from 'sentry/utils/timeSeries/fixtures/markLowConfidence';
import type {TimeSeriesItem} from 'sentry/views/dashboards/widgets/common/types';
import {Line} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/line';
import type {Plottable} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';

import type {TimeseriesAnnotation} from './annotations/timeseriesAnnotation';
import type {AnnotationCount, AnnotationItem} from './annotations/types';
import type {ChartLayer} from './chartLayersControl';
import {useChartLayers} from './useChartLayers';

jest.mock('sentry/utils/analytics');

const sampledValues: TimeSeriesItem[] = [
  {timestamp: 1, value: 1, sampleRate: 0.5},
  {timestamp: 2, value: 2, sampleRate: 0.5},
  {timestamp: 3, value: 3, sampleRate: 0.5},
];

const organization = OrganizationFixture({
  features: ['explore-data-fidelity-annotations'],
});

describe('useChartLayers', () => {
  let droppedDataRequest: jest.Mock;

  beforeEach(() => {
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    droppedDataRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-dropped/`,
      body: {
        droppedEvents: [OutcomeRowFixture({count: 10})],
        acceptedEvents: [OutcomeRowFixture({outcome: 'accepted', count: 90})],
        meta: {dataset: 'spans', start: 0, end: 0, interval: 0},
      },
    });
  });

  it('draws the dropped data band without a Layers control', async () => {
    const {result} = renderHookWithProviders(
      () =>
        useChartLayers({
          dataset: DiscoverDatasets.SPANS,
          interval: '1h',
          plottables: [],
          source: 'explore',
        }),
      {organization}
    );

    await waitFor(() => expect(result.current.droppedData.band).toBeDefined());
    expect(result.current.layerControl).toBeUndefined();
    expect(result.current.showConfidence).toBe(false);
  });

  it('draws no band when hidden', async () => {
    const {result} = renderHookWithProviders(
      () =>
        useChartLayers({
          dataset: DiscoverDatasets.SPANS,
          interval: '1h',
          plottables: [],
          source: 'explore',
          hidden: true,
        }),
      {organization}
    );

    await waitFor(() => expect(droppedDataRequest).toHaveBeenCalled());
    expect(result.current.droppedData.band).toBeUndefined();
  });

  describe('annotations', () => {
    const annotationsOrganization = OrganizationFixture({
      features: [
        'explore-data-fidelity-annotations',
        'timeseries-annotations',
        'timeseries-annotations-usecase-filter-change',
        'timeseries-annotations-usecase-feature-flag-change',
      ],
    });

    const bucketStart = new Date('2026-11-03T12:00:00Z').getTime();
    const countRow = {
      bucketStart: bucketStart / 1000,
      bucketEnd: bucketStart / 1000 + 3600,
      releases: 2,
      feature_flag_change: 1,
      inbound_filter_change: 0,
      pinned: [] as TimeseriesAnnotation[],
    };
    const emptyCountRow = {
      bucketStart: 0,
      bucketEnd: 3600,
      releases: 0,
      feature_flag_change: 0,
      inbound_filter_change: 0,
    };
    const flagChange: TimeseriesAnnotation = {
      id: '1',
      organizationId: '1',
      projectId: null,
      environmentId: null,
      startTimestamp: '2026-11-03T13:00:00Z',
      endTimestamp: null,
      intervalType: 'point',
      annotationType: 'feature_flag_change',
      scope: 'global',
      severity: 'low',
      pinned: false,
      title: 'new-checkout updated',
      description: "Feature flag 'new-checkout' updated via LaunchDarkly",
      tags: {flag: 'new-checkout', action: 'updated', provider: 'launchdarkly'},
      createdBy: null,
      createdByLabel: 'feature-flag-webhook',
      dateAdded: '2026-11-03T13:00:00Z',
      dateUpdated: '2026-11-03T13:00:00Z',
    };

    const counts: AnnotationCount[] = [
      {category: 'release', count: 2, start: bucketStart},
      {category: 'feature_flag_change', count: 1, start: bucketStart},
    ];

    const change: TimeseriesAnnotation = {
      id: '7',
      organizationId: '1',
      projectId: null,
      environmentId: null,
      startTimestamp: '2026-11-03T14:00:00Z',
      endTimestamp: null,
      intervalType: 'range',
      annotationType: 'inbound_filter_change',
      scope: 'global',
      severity: 'high',
      pinned: true,
      title: 'localhost updated',
      description: "Built-in filter 'localhost' for errors updated",
      tags: null,
      createdBy: null,
      createdByLabel: 'statuspage',
      dateAdded: '2026-11-03T14:00:00Z',
      dateUpdated: '2026-11-03T14:00:00Z',
    };
    const changeAnnotation: AnnotationItem = {
      id: 'timeseriesAnnotation:7',
      kind: 'timeseriesAnnotation',
      start: new Date('2026-11-03T14:00:00Z').getTime(),
      end: 'ongoing',
      title: 'localhost updated',
      description: 'Built-in filter for errors updated',
      category: 'inbound_filter_change',
      environmentId: null,
      pinned: true,
      severity: 'high',
    };

    let annotationsRequest: jest.Mock;
    let statsRequest: jest.Mock;
    let releasesRequest: jest.Mock;

    function renderAnnotationsHook({
      countRows,
      dataset = DiscoverDatasets.SPANS,
      organization: hookOrganization = annotationsOrganization,
    }: {
      countRows: Array<Partial<typeof countRow>>;
      dataset?: DiscoverDatasets;
      organization?: Organization;
    }) {
      releasesRequest = MockApiClient.addMockResponse({
        url: `/organizations/${hookOrganization.slug}/releases/stats/`,
        body: [],
      });
      statsRequest = MockApiClient.addMockResponse({
        url: `/organizations/${hookOrganization.slug}/timeseries-annotations/stats/`,
        body: countRows,
      });
      annotationsRequest = MockApiClient.addMockResponse({
        url: `/organizations/${hookOrganization.slug}/timeseries-annotations/`,
        body: {data: [flagChange, change]},
      });

      return renderHookWithProviders(
        () =>
          useChartLayers({dataset, interval: '1h', plottables: [], source: 'explore'}),
        {organization: hookOrganization}
      );
    }

    it('draws the annotations band from the stats endpoint alone, counting every enabled type in the dataset scope', async () => {
      const {result} = renderAnnotationsHook({countRows: [emptyCountRow, countRow]});

      await waitFor(() => expect(result.current.annotationCounts).toEqual(counts));
      expect(statsRequest).toHaveBeenCalledWith(
        `/organizations/${annotationsOrganization.slug}/timeseries-annotations/stats/`,
        expect.objectContaining({
          query: expect.objectContaining({
            interval: '1h',
            annotationType: ['releases', 'feature_flag_change', 'inbound_filter_change'],
            scope: ['spans', 'global'],
          }),
        })
      );
      expect(releasesRequest).not.toHaveBeenCalled();
      expect(annotationsRequest).not.toHaveBeenCalled();
      expect(result.current.layerControl).toBeUndefined();
    });

    it('draws errors-scoped annotations on errors charts', async () => {
      const {result} = renderAnnotationsHook({
        countRows: [countRow],
        dataset: DiscoverDatasets.ERRORS,
      });

      await waitFor(() => expect(result.current.annotationCounts).toEqual(counts));
      expect(statsRequest).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          query: expect.objectContaining({scope: ['errors', 'global']}),
        })
      );
    });

    it('counts only releases when no annotation type flag is on', async () => {
      renderAnnotationsHook({
        countRows: [],
        organization: OrganizationFixture({
          features: ['explore-data-fidelity-annotations', 'timeseries-annotations'],
        }),
      });

      await waitFor(() =>
        expect(statsRequest).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            query: expect.objectContaining({annotationType: ['releases']}),
          })
        )
      );
    });

    it('marks the pinned annotations from the stats endpoint', async () => {
      const {result} = renderAnnotationsHook({
        countRows: [{...countRow, pinned: [{...flagChange, pinned: true}, change]}],
      });

      await waitFor(() =>
        expect(result.current.pinnedAnnotations).toEqual([
          expect.objectContaining({id: 'flag:1', kind: 'flag', pinned: true}),
          changeAnnotation,
        ])
      );
    });

    it('opens the drawer on the Annotations tab, focused on a clicked bucket, and tracks what was clicked', async () => {
      const {result, router} = renderAnnotationsHook({countRows: [countRow]});
      await waitFor(() => expect(result.current.annotationCounts).toEqual(counts));

      act(() =>
        result.current.onAnnotationClick(
          {start: 1000, end: 2000},
          {element: 'marker', categories: ['release', 'custom'], count: 3}
        )
      );

      await waitFor(() => expect(router.location.query.contextTab).toBe('annotations'));
      expect(router.location.query.droppedData).toBe('spans');
      expect(router.location.query.contextStart).toBe('1000');
      expect(router.location.query.contextEnd).toBe('2000');
      expect(trackAnalytics).toHaveBeenCalledWith('explore.chart_context.drawer_opened', {
        organization: annotationsOrganization,
        dataset: DiscoverDatasets.SPANS,
        source: 'explore',
        tab: 'annotations',
        focused: true,
        entry_point: 'marker',
        categories: ['release', 'custom'],
        annotation_count: 3,
      });
    });

    it('marks annotations as loading until the stats arrive', async () => {
      const {result} = renderAnnotationsHook({countRows: [countRow]});

      expect(result.current.isAnnotationsLoading).toBe(true);

      await waitFor(() => expect(result.current.annotationCounts).toEqual(counts));
      expect(result.current.isAnnotationsLoading).toBe(false);
    });

    it('draws no annotations band when the range has none', async () => {
      const {result} = renderAnnotationsHook({countRows: []});

      await waitFor(() => expect(result.current.annotationCounts).toEqual([]));
      expect(result.current.pinnedAnnotations).toBeUndefined();
    });

    it.each([
      [DiscoverDatasets.OURLOGS, 'logs'],
      [DiscoverDatasets.TRACEMETRICS, 'tracemetrics'],
    ])('counts annotations in the %s chart scope', async (dataset, scope) => {
      statsRequest = MockApiClient.addMockResponse({
        url: `/organizations/${annotationsOrganization.slug}/timeseries-annotations/stats/`,
        body: [countRow],
      });

      const {result} = renderHookWithProviders(
        () =>
          useChartLayers({dataset, interval: '1h', plottables: [], source: 'explore'}),
        {organization: annotationsOrganization}
      );

      await waitFor(() => expect(result.current.annotationCounts).toEqual(counts));
      expect(statsRequest).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          query: expect.objectContaining({scope: [scope, 'global']}),
        })
      );
    });
  });

  it('has no layers and requests nothing when disabled', () => {
    const {result} = renderHookWithProviders(
      () =>
        useChartLayers({
          dataset: DiscoverDatasets.SPANS,
          interval: '1h',
          plottables: [],
          source: 'explore',
          enabled: false,
        }),
      {organization}
    );

    expect(result.current.layerControl).toBeUndefined();
    expect(droppedDataRequest).not.toHaveBeenCalled();
  });

  describe('confidence', () => {
    const confidenceOrganization = OrganizationFixture({
      features: [
        'explore-data-fidelity-annotations',
        'data-browsing-time-series-confidence',
      ],
    });
    const lowConfidencePlottables = [
      new Line(markLowConfidence(TimeSeriesFixture({values: sampledValues}), [2])),
    ];
    const allLowConfidencePlottables = [
      new Line(markLowConfidence(TimeSeriesFixture({values: sampledValues}), [1, 2, 3])),
    ];
    const highConfidencePlottables = [
      new Line(markLowConfidence(TimeSeriesFixture({values: sampledValues}), [])),
    ];

    function renderConfidenceHook(plottables: Plottable[]) {
      return renderHookWithProviders(
        props =>
          useChartLayers({
            dataset: DiscoverDatasets.SPANS,
            interval: '1h',
            plottables: props.plottables,
            source: 'explore',
          }),
        {organization: confidenceOrganization, initialProps: {plottables}}
      );
    }

    function getConfidenceLayer(layers: ChartLayer[] | undefined) {
      return layers?.find(layer => layer.value === 'confidence');
    }

    it('toggles and tracks low-confidence markers from the Confidence layer', async () => {
      const {result} = renderConfidenceHook(lowConfidencePlottables);

      await waitFor(() => expect(result.current.droppedData.band).toBeDefined());
      expect(result.current.showConfidence).toBe(true);

      act(() => result.current.layerControl!.onChange('confidence', false));

      expect(result.current.showConfidence).toBe(false);
      expect(result.current.droppedData.band).toBeDefined();
      expect(trackAnalytics).toHaveBeenCalledWith('explore.confidence.layer_toggled', {
        organization: confidenceOrganization,
        dataset: DiscoverDatasets.SPANS,
        source: 'explore',
        selected: false,
      });
    });

    it('disables the Confidence layer when no data is low confidence', async () => {
      const {result} = renderConfidenceHook(highConfidencePlottables);

      await waitFor(() =>
        expect(getConfidenceLayer(result.current.layerControl?.layers)).toEqual({
          value: 'confidence',
          label: 'Confidence',
          selected: false,
          disabled: true,
          tooltip: 'No low-confidence data in this chart',
        })
      );
      expect(result.current.showConfidence).toBe(false);
    });

    it('selects the Confidence layer once low-confidence data arrives', async () => {
      const {result, rerender} = renderConfidenceHook([]);

      await waitFor(() =>
        expect(getConfidenceLayer(result.current.layerControl?.layers)?.disabled).toBe(
          true
        )
      );

      rerender({plottables: lowConfidencePlottables});

      expect(getConfidenceLayer(result.current.layerControl?.layers)).toEqual(
        expect.objectContaining({selected: true, disabled: false})
      );
      expect(result.current.showConfidence).toBe(true);
    });

    it('shows the low confidence badge only when almost all data is low confidence', async () => {
      const {result, rerender} = renderConfidenceHook([
        new Line(
          markLowConfidence(
            TimeSeriesFixture({
              values: sampledValues,
              meta: {valueType: 'integer', valueUnit: null, interval: 1},
            }),
            [2]
          )
        ),
      ]);

      await waitFor(() => expect(result.current.droppedData.band).toBeDefined());
      expect(result.current.showLowConfidenceBadge).toBe(false);

      rerender({plottables: allLowConfidencePlottables});

      expect(result.current.showLowConfidenceBadge).toBe(true);
    });

    it('hides the low confidence badge without the confidence flag', async () => {
      const {result} = renderHookWithProviders(
        () =>
          useChartLayers({
            dataset: DiscoverDatasets.SPANS,
            interval: '1h',
            plottables: allLowConfidencePlottables,
            source: 'explore',
          }),
        {organization}
      );

      await waitFor(() => expect(result.current.droppedData.band).toBeDefined());
      expect(result.current.showLowConfidenceBadge).toBe(false);
    });
  });
});

describe('useChartLayers anomalies', () => {
  const anomaliesOrganization = OrganizationFixture({features: []});

  beforeEach(() => {
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
  });

  function renderAnomaliesHook(disabledReason?: string) {
    return renderHookWithProviders(
      () =>
        useChartLayers({
          anomalies: {disabledReason},
          dataset: DiscoverDatasets.SPANS,
          interval: '1h',
          plottables: [],
          source: 'explore',
        }),
      {organization: anomaliesOrganization}
    );
  }

  it('offers an Anomalies layer that is off until selected', () => {
    const {result} = renderAnomaliesHook();

    expect(result.current.layerControl?.layers).toEqual([
      {
        value: 'anomalies',
        label: 'Anomalies',
        selected: false,
        disabled: false,
        tooltip: undefined,
      },
    ]);
    expect(result.current.showAnomalies).toBe(false);

    act(() => result.current.layerControl!.onChange('anomalies', true));

    expect(result.current.showAnomalies).toBe(true);
    expect(result.current.layerControl?.layers[0]?.selected).toBe(true);
  });

  it('disables the Anomalies layer with the reason detection cannot run', () => {
    const {result} = renderAnomaliesHook('Remove the group by to detect anomalies');

    act(() => result.current.layerControl!.onChange('anomalies', true));

    expect(result.current.layerControl?.layers[0]).toEqual(
      expect.objectContaining({
        disabled: true,
        selected: false,
        tooltip: 'Remove the group by to detect anomalies',
      })
    );
    expect(result.current.showAnomalies).toBe(false);
  });
});
