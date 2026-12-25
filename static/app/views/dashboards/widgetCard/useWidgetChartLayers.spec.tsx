import {OrganizationFixture} from 'sentry-fixture/organization';
import {OutcomeRowFixture} from 'sentry-fixture/outcomeRow';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {WidgetFixture} from 'sentry-fixture/widget';

import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {trackAnalytics} from 'sentry/utils/analytics';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {DisplayType, WidgetType} from 'sentry/views/dashboards/types';

import {useWidgetChartLayers} from './useWidgetChartLayers';

jest.mock('sentry/utils/analytics');

const organization = OrganizationFixture({
  features: ['explore-data-fidelity-annotations', 'dashboards-data-fidelity-annotations'],
});
const spansWidget = WidgetFixture({widgetType: WidgetType.SPANS});

describe('useWidgetChartLayers', () => {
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

  it('returns the dropped data band for supported widgets', async () => {
    const {result} = renderHookWithProviders(
      () => useWidgetChartLayers({widget: spansWidget, interval: '5m'}),
      {organization}
    );

    await waitFor(() => expect(result.current.droppedData.band).toBeDefined());
  });

  it('tracks opening the drawer from the band as a dashboards event', async () => {
    const {result} = renderHookWithProviders(
      () => useWidgetChartLayers({widget: spansWidget, interval: '5m'}),
      {organization}
    );

    await waitFor(() => expect(result.current.droppedData.band).toBeDefined());
    act(() => result.current.droppedData.band!.onClick!());

    expect(trackAnalytics).toHaveBeenCalledWith('explore.dropped_data.drawer_opened', {
      organization,
      dataset: 'spans',
      source: 'dashboards',
    });
  });

  it.each([
    [
      'the widget type is unsupported',
      {widgetType: WidgetType.TRANSACTIONS},
      organization,
    ],
    ['the flag is off', {}, OrganizationFixture()],
  ])('does not request dropped data when %s', (_name, widgetProps, org) => {
    renderHookWithProviders(
      () =>
        useWidgetChartLayers({widget: {...spansWidget, ...widgetProps}, interval: '5m'}),
      {organization: org}
    );

    expect(droppedDataRequest).not.toHaveBeenCalled();
  });

  it('toggles and tracks releases from the Releases layer', () => {
    const releasesOrganization = OrganizationFixture();
    const {result} = renderHookWithProviders(
      () => useWidgetChartLayers({widget: spansWidget, interval: '5m'}),
      {organization: releasesOrganization}
    );

    expect(result.current.showReleases).toBe(true);
    expect(result.current.layerControl?.layers).toEqual([
      {value: 'releases', label: 'Releases', selected: true},
    ]);

    act(() => result.current.layerControl?.onChange('releases', false));

    expect(result.current.showReleases).toBe(false);
    expect(result.current.layerControl?.layers[0]?.selected).toBe(false);
    expect(trackAnalytics).toHaveBeenCalledWith('releases.bubbles_legend', {
      organization: releasesOrganization,
      selected: false,
    });
  });

  it('draws the dropped data band without a Dropped data layer', async () => {
    const {result} = renderHookWithProviders(
      () => useWidgetChartLayers({widget: spansWidget, interval: '5m'}),
      {organization}
    );

    await waitFor(() => expect(result.current.droppedData.band).toBeDefined());
    expect(result.current.layerControl?.layers.map(layer => layer.value)).toEqual([
      'releases',
    ]);
  });

  it('draws no dropped data band when hidden', async () => {
    const {result} = renderHookWithProviders(
      () => useWidgetChartLayers({widget: spansWidget, interval: '5m', hidden: true}),
      {organization}
    );

    await waitFor(() => expect(droppedDataRequest).toHaveBeenCalled());
    expect(result.current.droppedData.band).toBeUndefined();
  });

  describe('annotations', () => {
    const annotationsOrganization = OrganizationFixture({
      features: ['timeseries-annotations'],
    });
    let annotationStatsRequest: jest.Mock;

    beforeEach(() => {
      annotationStatsRequest = MockApiClient.addMockResponse({
        url: `/organizations/${annotationsOrganization.slug}/timeseries-annotations/stats/`,
        body: [{bucketStart: 1_000, bucketEnd: 4_600, releases: 2}],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${annotationsOrganization.slug}/timeseries-annotations/`,
        body: {data: []},
      });
    });

    it('draws releases in the annotations band instead of as bubbles', async () => {
      const {result} = renderHookWithProviders(
        () => useWidgetChartLayers({widget: spansWidget, interval: '1h'}),
        {organization: annotationsOrganization}
      );

      await waitFor(() =>
        expect(result.current.annotations?.counts).toEqual([
          {category: 'release', count: 2, start: 1_000_000},
        ])
      );
      expect(result.current.showReleases).toBe(false);
      expect(result.current.layerControl).toBeUndefined();
    });

    it('opens the Annotations tab on the clicked bucket', async () => {
      const {result, router} = renderHookWithProviders(
        () =>
          useWidgetChartLayers({
            widget: WidgetFixture({widgetType: WidgetType.ERRORS}),
            interval: '1h',
          }),
        {organization: annotationsOrganization}
      );

      act(() =>
        result.current.annotations?.onClick?.(
          {start: 1_000, end: 2_000},
          {element: 'band', categories: ['release'], count: 1}
        )
      );

      await waitFor(() =>
        expect(router.location.query).toEqual(
          expect.objectContaining({
            droppedData: 'errors',
            contextTab: 'annotations',
            contextStart: '1000',
            contextEnd: '2000',
          })
        )
      );
    });

    it('has no annotations for widget types without an annotation scope', () => {
      const {result} = renderHookWithProviders(
        () =>
          useWidgetChartLayers({
            widget: WidgetFixture({widgetType: WidgetType.TRANSACTIONS}),
            interval: '1h',
          }),
        {organization: annotationsOrganization}
      );

      expect(annotationStatsRequest).not.toHaveBeenCalled();
      expect(result.current.annotations).toBeUndefined();
      expect(result.current.showReleases).toBe(true);
    });

    it('draws no annotations when hidden', async () => {
      const {result} = renderHookWithProviders(
        () => useWidgetChartLayers({widget: spansWidget, interval: '1h', hidden: true}),
        {organization: annotationsOrganization}
      );

      await waitFor(() => expect(annotationStatsRequest).toHaveBeenCalled());
      expect(result.current.annotations?.counts).toBeUndefined();
    });
  });

  describe('confidence', () => {
    const confidenceOrganization = OrganizationFixture({
      features: ['data-browsing-time-series-confidence'],
    });

    it.each([WidgetType.SPANS, WidgetType.LOGS, WidgetType.TRACEMETRICS])(
      'offers the Confidence layer on %s widgets',
      widgetType => {
        const {result} = renderHookWithProviders(
          () => useWidgetChartLayers({widget: WidgetFixture({widgetType})}),
          {organization: confidenceOrganization}
        );

        expect(result.current.showConfidence).toBe(true);
        expect(result.current.layerControl?.layers).toContainEqual({
          value: 'confidence',
          label: 'Confidence',
          selected: true,
        });
      }
    );

    it.each([
      [
        'the widget type has no confidence data',
        WidgetType.ERRORS,
        confidenceOrganization,
      ],
      ['the flag is off', WidgetType.SPANS, OrganizationFixture()],
    ])('leaves out the Confidence layer when %s', (_name, widgetType, org) => {
      const {result} = renderHookWithProviders(
        () => useWidgetChartLayers({widget: WidgetFixture({widgetType})}),
        {organization: org}
      );

      expect(result.current.showConfidence).toBe(false);
      expect(result.current.layerControl?.layers.map(layer => layer.value)).toEqual([
        'releases',
      ]);
    });

    it('does not show confidence when disabled', () => {
      const {result} = renderHookWithProviders(
        () => useWidgetChartLayers({widget: spansWidget, enabled: false}),
        {organization: confidenceOrganization}
      );

      expect(result.current.showConfidence).toBe(false);
    });

    it('toggles and tracks confidence from the Confidence layer', () => {
      const {result} = renderHookWithProviders(
        () => useWidgetChartLayers({widget: spansWidget}),
        {organization: confidenceOrganization}
      );

      act(() => result.current.layerControl?.onChange('confidence', false));

      expect(result.current.showConfidence).toBe(false);
      expect(
        result.current.layerControl?.layers.find(layer => layer.value === 'confidence')
          ?.selected
      ).toBe(false);
      expect(trackAnalytics).toHaveBeenCalledWith('explore.confidence.layer_toggled', {
        organization: confidenceOrganization,
        dataset: DiscoverDatasets.SPANS,
        source: 'dashboards',
        selected: false,
      });
    });
  });

  it('offers only the Confidence layer on heat maps', () => {
    const {result} = renderHookWithProviders(
      () =>
        useWidgetChartLayers({
          widget: WidgetFixture({
            displayType: DisplayType.HEATMAP,
            widgetType: WidgetType.TRACEMETRICS,
          }),
        }),
      {
        organization: OrganizationFixture({
          features: [
            'data-browsing-time-series-confidence',
            'explore-data-fidelity-annotations',
            'dashboards-data-fidelity-annotations',
            'timeseries-annotations',
          ],
        }),
      }
    );

    expect(result.current.layerControl?.layers).toEqual([
      {value: 'confidence', label: 'Confidence', selected: true},
    ]);
    expect(result.current.showReleases).toBe(false);
    expect(result.current.annotations).toBeUndefined();
    expect(droppedDataRequest).not.toHaveBeenCalled();
  });

  it('has no layers when disabled', () => {
    const {result} = renderHookWithProviders(
      () => useWidgetChartLayers({widget: spansWidget, enabled: false}),
      {organization}
    );

    expect(result.current.layerControl).toBeUndefined();
  });

  it('turns off releases for mobile builds widgets', () => {
    const {result} = renderHookWithProviders(
      () =>
        useWidgetChartLayers({
          widget: WidgetFixture({widgetType: WidgetType.PREPROD_APP_SIZE}),
        }),
      {organization}
    );

    expect(result.current.showReleases).toBe(false);
    expect(result.current.layerControl).toBeUndefined();
  });
});
