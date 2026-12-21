import {lazy, useCallback, useEffect, useRef} from 'react';
import {useLocation} from 'react-router';
import isEqual from 'lodash/isEqual';
import {createLoader, parseAsString, useQueryStates} from 'nuqs';

import {useDrawer} from '@sentry/scraps/drawer';

import type {AnnotationKind} from 'sentry/components/charts/annotations/types';
import {buildAskSeerPrompt} from 'sentry/components/droppedData/drawer/askSeer';
import {droppedAndFilteredLabel} from 'sentry/components/droppedData/outcomes';
import type {ReasonRow} from 'sentry/components/droppedData/outcomeSections';
import type {UseDroppedDataParams} from 'sentry/components/droppedData/useDroppedData';
import {LazyLoad} from 'sentry/components/lazyLoad';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {DroppedDataAnalyticsSource} from 'sentry/utils/analytics/exploreAnalyticsEvents';
import {defined} from 'sentry/utils/defined';
import {DiscoverDatasetToUrlParam} from 'sentry/utils/discover/types';
import {isSeerExplorerEnabled} from 'sentry/utils/seer/isSeerExplorerEnabled';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useSeerExplorerContext} from 'sentry/views/seerExplorer/useSeerExplorerContext';

import type {ChartContextDrawerTarget} from './chartContextDrawer';
import {
  ANNOTATION_FOCUS_PARSERS,
  ANNOTATION_LIST_PARSERS,
  CHART_CONTEXT_TAB_PARSERS,
} from './chartContextParsers';

// Every chart with a dropped data or annotations band uses this hook, so load the drawer's
// UI only when it opens.
const LazyChartContextDrawer = lazy(() =>
  import('./chartContextDrawer').then(module => ({default: module.ChartContextDrawer}))
);

const CHART_CONTEXT_DRAWER_PARSERS = {
  droppedData: parseAsString,
  ...CHART_CONTEXT_TAB_PARSERS,
  ...ANNOTATION_LIST_PARSERS,
  ...ANNOTATION_FOCUS_PARSERS,
};

const loadDroppedDataQuery = createLoader(CHART_CONTEXT_DRAWER_PARSERS);

interface UseChartContextDrawerOptions {
  source: DroppedDataAnalyticsSource;
  annotationKinds?: readonly AnnotationKind[];
  enabled?: boolean;
  showAnnotationTabs?: boolean;
  showDroppedDataTab?: boolean;
}

export function useChartContextDrawer(
  {dataset, interval, projects}: UseDroppedDataParams,
  {
    source,
    annotationKinds,
    enabled = true,
    showAnnotationTabs = false,
    showDroppedDataTab = true,
  }: UseChartContextDrawerOptions
) {
  const organization = useOrganization();
  const {openDrawer, isDrawerOpen, isAnyDrawerOpen} = useDrawer();
  const {pathname} = useLocation();
  // The param carries the dataset so a page with several charts opens the drawer
  // for the chart whose dataset matches, not whichever mounts first.
  const paramValue = DiscoverDatasetToUrlParam[dataset];
  const [{droppedData}, setDrawerQuery] = useQueryStates(CHART_CONTEXT_DRAWER_PARSERS);
  const isDrawerInUrl = droppedData === paramValue;
  const renderedQueryRef = useRef({interval, projects, annotationKinds});

  const {openSeerExplorer} = useSeerExplorerContext();
  const openSeerExplorerRef = useRef(openSeerExplorer);
  useEffect(() => {
    openSeerExplorerRef.current = openSeerExplorer;
  });
  const handleAskSeer = useCallback(
    (row: ReasonRow) => {
      trackAnalytics('explore.dropped_data.ask_seer_clicked', {
        organization,
        dataset,
        source,
        outcome: row.outcome,
        reason: row.reason,
      });
      openSeerExplorerRef.current({
        initialQuery: buildAskSeerPrompt({
          dataset,
          outcome: row.outcome,
          reason: row.reason,
        }),
      });
    },
    [dataset, organization, source]
  );
  const onAskSeer = isSeerExplorerEnabled(organization) ? handleAskSeer : undefined;

  useEffect(() => {
    if (!enabled || !isDrawerInUrl) {
      return;
    }
    const query = {interval, projects, annotationKinds};
    const isStale = isDrawerOpen && !isEqual(renderedQueryRef.current, query);
    if (isAnyDrawerOpen && !isStale) {
      return;
    }
    renderedQueryRef.current = query;
    openDrawer(
      () => (
        <LazyLoad
          LazyComponent={LazyChartContextDrawer}
          dataset={dataset}
          interval={interval}
          projects={projects}
          source={source}
          annotationKinds={annotationKinds}
          onAskSeer={onAskSeer}
          showAnnotationTabs={showAnnotationTabs}
          showDroppedDataTab={showDroppedDataTab}
        />
      ),
      {
        ariaLabel: showAnnotationTabs
          ? t('Chart Context')
          : droppedAndFilteredLabel(dataset),
        drawerKey: 'dropped-data-drawer',
        shouldCloseOnLocationChange: nextLocation =>
          nextLocation.pathname !== pathname ||
          loadDroppedDataQuery(nextLocation.search ?? '').droppedData !== paramValue,
        onClose: () => {
          void setDrawerQuery(
            {
              droppedData: null,
              contextTab: null,
              contextTypes: null,
              contextSort: null,
              contextSortDir: null,
              contextStart: null,
              contextEnd: null,
            },
            {history: 'replace'}
          );
        },
      }
    );
  }, [
    enabled,
    isDrawerInUrl,
    isDrawerOpen,
    isAnyDrawerOpen,
    openDrawer,
    dataset,
    paramValue,
    interval,
    projects,
    source,
    annotationKinds,
    onAskSeer,
    showAnnotationTabs,
    showDroppedDataTab,
    pathname,
    setDrawerQuery,
  ]);

  return useCallback(
    ({tab = 'dropped-data', focus, clicked}: ChartContextDrawerTarget = {}) => {
      if (tab === 'dropped-data') {
        trackAnalytics('explore.dropped_data.drawer_opened', {
          organization,
          dataset,
          source,
        });
      } else {
        trackAnalytics('explore.chart_context.drawer_opened', {
          organization,
          dataset,
          source,
          tab,
          focused: defined(focus),
          ...(clicked
            ? {
                entry_point: clicked.element,
                categories: clicked.categories,
                annotation_count: clicked.count,
              }
            : {}),
        });
      }
      void setDrawerQuery(
        {
          droppedData: paramValue,
          contextTab: tab === 'dropped-data' ? null : tab,
          contextStart: focus?.start ?? null,
          contextEnd: focus?.end ?? null,
        },
        {history: 'push'}
      );
    },
    [organization, dataset, source, paramValue, setDrawerQuery]
  );
}
