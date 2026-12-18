import {Fragment, useMemo, useRef} from 'react';
import styled from '@emotion/styled';
import {IconSort} from '@sentry/icons/sort';
import {useQueryStates} from 'nuqs';

import {Button} from '@sentry/scraps/button';
import {CompactSelect, MenuComponents} from '@sentry/scraps/compactSelect';
import {EmptyState} from '@sentry/scraps/emptyState';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Heading, Text} from '@sentry/scraps/text';
import {useResolvedTheme} from '@sentry/scraps/theme';

import {
  ANNOTATION_CATEGORIES,
  annotationCategoriesIn,
  totalAnnotationCount,
} from 'sentry/components/charts/annotations/kinds';
import type {
  AnnotationCategory,
  AnnotationCount,
  AnnotationItem,
  AnnotationKind,
} from 'sentry/components/charts/annotations/types';
import {usePageFilterDates} from 'sentry/components/checkInTimeline/hooks/useMonitorDates';
import {Count} from 'sentry/components/count';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {PageFilterBar} from 'sentry/components/pageFilters/pageFilterBar';
import {useStagedCompactSelect} from 'sentry/components/pageFilters/useStagedCompactSelect';
import {t, tn} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {DroppedDataAnalyticsSource} from 'sentry/utils/analytics/exploreAnalyticsEvents';
import {defined} from 'sentry/utils/defined';
import type {DiscoverDatasets} from 'sentry/utils/discover/types';
import {intervalToMilliseconds} from 'sentry/utils/duration/intervalToMilliseconds';
import type {TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';
import {useOrganization} from 'sentry/utils/useOrganization';

import {
  getAnnotationCategoryColors,
  getAnnotationIconColors,
} from './annotationCategoryColors';
import {
  ANNOTATION_FOCUS_PARSERS,
  AnnotationsChart,
  getAnnotationBucket,
} from './annotationsChart';
import {AnnotationsChartLegend} from './annotationsChartLegend';
import {AnnotationsList} from './annotationsList';
import {
  useAnnotationListRows,
  type AnnotationListSort,
  type AnnotationListSortDirection,
} from './useAnnotationListRows';

const CATEGORY_ORDER = Object.keys(ANNOTATION_CATEGORIES) as AnnotationCategory[];

function intersectRanges(a: TimeRange, b: TimeRange): TimeRange | null {
  const start = Math.max(a.start, b.start);
  const end = Math.min(a.end, b.end);
  return start < end ? {start, end} : null;
}

interface AnnotationsPanelProps {
  annotationKinds: readonly AnnotationKind[];
  counts: readonly AnnotationCount[];
  dataset: DiscoverDatasets;
  interval: string;
  pinned: readonly AnnotationItem[];
  source: DroppedDataAnalyticsSource;
  isError?: boolean;
  isLoading?: boolean;
  onRetry?: () => void;
}

export function AnnotationsPanel({
  annotationKinds,
  counts,
  pinned,
  dataset,
  interval,
  source,
  isLoading = false,
  isError = false,
  onRetry,
}: AnnotationsPanelProps) {
  const theme = useResolvedTheme();
  const organization = useOrganization();
  const {since, until} = usePageFilterDates();
  const timeRange = {start: since.getTime(), end: until.getTime()};
  const [{contextStart, contextEnd}, setFocusQuery] = useQueryStates(
    ANNOTATION_FOCUS_PARSERS,
    {history: 'replace'}
  );
  const selectedChip =
    defined(contextStart) && defined(contextEnd)
      ? {start: contextStart, end: contextEnd}
      : null;
  // The chip can start before the page's time range or, after the range
  // changes, miss it altogether
  const focus = selectedChip && intersectRanges(selectedChip, timeRange);
  const focusedCounts =
    selectedChip && focus
      ? counts.filter(({start}) => {
          const bucket = getAnnotationBucket(
            start,
            intervalToMilliseconds(interval),
            timeRange
          );
          return bucket >= selectedChip.start && bucket < selectedChip.end;
        })
      : counts;

  const {
    rows,
    isLoading: isListLoading,
    isError: isListError,
    isUpdating: isListUpdating,
    refetch: refetchList,
    page,
    hasPrevious,
    hasNext,
    goToPage,
    selectedTypes,
    sort,
    direction,
    setTypes,
    setSort,
  } = useAnnotationListRows({annotationKinds, dataset, interval, focus});

  const categoryCounts = CATEGORY_ORDER.filter(
    category =>
      selectedTypes?.includes(category) ||
      focusedCounts.some(count => count.category === category)
  ).map(category => ({
    category,
    count: totalAnnotationCount(
      focusedCounts.filter(count => count.category === category)
    ),
  }));
  const chartCounts = useMemo(
    () =>
      counts.filter(({category}) => !selectedTypes || selectedTypes.includes(category)),
    [counts, selectedTypes]
  );
  const chartPinned = useMemo(
    () =>
      pinned.filter(({category}) => !selectedTypes || selectedTypes.includes(category)),
    [pinned, selectedTypes]
  );

  const categoryColors = getAnnotationCategoryColors(theme);
  const iconColors = getAnnotationIconColors(theme);
  const categories = categoryCounts.map(({category}) => category);
  const selectedCategories = selectedTypes
    ? categories.filter(category => selectedTypes.includes(category))
    : [];

  const legendCategories = annotationCategoriesIn(counts);

  const commitTypes = (
    nextTypes: AnnotationCategory[] | null,
    allCategories: AnnotationCategory[]
  ) => {
    setTypes(nextTypes);
    trackAnalytics('explore.chart_context.annotation_types_changed', {
      organization,
      dataset,
      source,
      categories: nextTypes ?? allCategories,
    });
  };

  const changeTypes = (nextCategories: AnnotationCategory[]) => {
    const nextTypes =
      nextCategories.length === 0 || nextCategories.length === categories.length
        ? null
        : nextCategories;
    // Closing the menu commits even without changes, which would reset the page.
    const isUnchanged =
      new Set(nextCategories).symmetricDifference(new Set(selectedCategories)).size ===
        0 ||
      (nextTypes === null && selectedTypes === null);
    if (isUnchanged) {
      return;
    }
    commitTypes(nextTypes, categories);
  };
  const showAllTypes = () => {
    if (selectedTypes !== null) {
      commitTypes(null, categories);
    }
  };
  const changeLegendTypes = (nextTypes: AnnotationCategory[] | null) => {
    if (nextTypes === null && selectedTypes === null) {
      return;
    }
    commitTypes(nextTypes, legendCategories);
  };

  const toggleTypeRef = useRef<((category: AnnotationCategory) => void) | undefined>(
    undefined
  );
  const typeSelect = useStagedCompactSelect({
    value: selectedCategories,
    options: categoryCounts.map(({category, count}) => {
      const {label, icon: CategoryIcon} = ANNOTATION_CATEGORIES[category];
      return {
        value: category,
        label,
        leadingItems: (state: {isSelected: boolean}) => (
          <Fragment>
            <MenuComponents.Checkbox
              checked={state.isSelected}
              onChange={() => toggleTypeRef.current?.(category)}
              aria-label={t('Select %s', label)}
              tabIndex={-1}
            />
            <CategoryIcon size="xs" style={{color: iconColors[category]}} />
          </Fragment>
        ),
        trailingItems: (
          <Text variant="muted" size="sm">
            <Count value={count} />
          </Text>
        ),
      };
    }),
    onChange: changeTypes,
    multiple: true,
  });
  // oxlint-disable-next-line react/refs
  toggleTypeRef.current = typeSelect.toggleOption;
  const hasStagedTypes =
    new Set(typeSelect.value).symmetricDifference(new Set(selectedCategories)).size > 0;

  const changeSort = (
    nextSort: AnnotationListSort,
    nextDirection: AnnotationListSortDirection
  ) => {
    setSort(nextSort, nextDirection);
    trackAnalytics('explore.chart_context.annotation_sort_changed', {
      organization,
      dataset,
      source,
      sort: nextSort,
      direction: nextDirection,
    });
  };
  const changePage = (delta: -1 | 1) => {
    goToPage(delta);
    trackAnalytics('explore.chart_context.annotation_page_changed', {
      organization,
      dataset,
      source,
      direction: delta === 1 ? 'next' : 'previous',
      page: page + delta,
      focused: defined(focus),
    });
  };

  const trackReleaseClick = () =>
    trackAnalytics('explore.chart_context.annotation_release_clicked', {
      organization,
      dataset,
      source,
      page,
      focused: defined(focus),
    });

  const listEmptyState = hasPrevious ? (
    <EmptyState title={t('No more annotations.')} />
  ) : selectedTypes ? (
    <EmptyState
      title={
        selectedTypes.length === 0
          ? t('No annotation types selected.')
          : t('No annotations match these types.')
      }
      action={
        <Button size="sm" onClick={showAllTypes}>
          {t('Show all types')}
        </Button>
      }
    />
  ) : focus ? (
    <EmptyState
      title={t('No annotations in the selected stretch.')}
      action={
        <Button
          size="sm"
          onClick={() => void setFocusQuery({contextStart: null, contextEnd: null})}
        >
          {t('Clear selection')}
        </Button>
      }
    />
  ) : (
    <EmptyState title={t('No annotations to list.')} />
  );

  const directionToggleLabel =
    direction === 'desc' ? t('Sort ascending') : t('Sort descending');

  if (isError) {
    return (
      <Container padding="xl 2xl">
        <LoadingError
          message={t('There was an error loading annotations.')}
          onRetry={onRetry}
        />
      </Container>
    );
  }

  if (isLoading) {
    return (
      <Container padding="xl 2xl">
        <LoadingIndicator />
      </Container>
    );
  }

  if (counts.length === 0) {
    return (
      <Container padding="xl 2xl">
        <EmptyState
          title={t('No annotations')}
          description={t('There are no annotations in this time range.')}
        />
      </Container>
    );
  }

  return (
    <Fragment>
      <Stack background="primary" padding="xl 2xl lg" gap="md">
        <Stack gap="sm">
          <Heading as="h2" size="lg">
            {tn('%s annotation', '%s annotations', totalAnnotationCount(chartCounts))}
          </Heading>
          <Text size="sm">
            {t('Your releases, flag changes, and filters are listed below.')}
          </Text>
        </Stack>
        <AnnotationsChartLegend
          categories={legendCategories}
          colors={categoryColors}
          selectedTypes={selectedTypes}
          onChange={changeLegendTypes}
        />
        <AnnotationsChart
          counts={chartCounts}
          pinned={chartPinned}
          colors={categoryColors}
          dataset={dataset}
          interval={interval}
          source={source}
          timeRange={timeRange}
        />
      </Stack>
      <Stack flex="1" gap="xl" background="secondary" padding="2xl">
        <Flex align="center" justify="between" gap="md">
          <CompactSelect
            mode="grid"
            multiple
            size="sm"
            {...typeSelect.compactSelectProps}
            search={false}
            menuWidth="max-content"
            menuHeaderTrailingItems={
              typeSelect.value.length > 0 ? (
                <MenuComponents.ResetButton
                  onClick={() => {
                    typeSelect.dispatch({type: 'remove staged'});
                    showAllTypes();
                  }}
                />
              ) : null
            }
            menuFooter={
              hasStagedTypes ? (
                <Flex gap="md" align="center" justify="end">
                  <MenuComponents.CancelButton
                    onClick={() => typeSelect.dispatch({type: 'remove staged'})}
                  />
                  <MenuComponents.ApplyButton
                    onClick={() => {
                      typeSelect.dispatch({type: 'remove staged'});
                      changeTypes(typeSelect.value);
                    }}
                  />
                </Flex>
              ) : null
            }
            trigger={triggerProps => (
              <OverlayTrigger.Button {...triggerProps} aria-label={t('Annotation types')}>
                {typeSelect.value.length > 0
                  ? triggerProps.children
                  : selectedTypes?.length === 0
                    ? t('None')
                    : t('All')}
              </OverlayTrigger.Button>
            )}
          />
          <SortBar size="sm">
            <CompactSelect
              size="sm"
              value={sort}
              options={[
                {value: 'time', label: t('Time')},
                {value: 'kind', label: t('Kind')},
              ]}
              onChange={option => changeSort(option.value, direction)}
              trigger={triggerProps => (
                <OverlayTrigger.Button {...triggerProps} prefix={t('Sort By')} />
              )}
            />
            <Container data-sort-direction>
              <Button
                size="sm"
                icon={<IconSort />}
                aria-label={directionToggleLabel}
                tooltipProps={{title: directionToggleLabel}}
                onClick={() => changeSort(sort, direction === 'desc' ? 'asc' : 'desc')}
              />
            </Container>
          </SortBar>
        </Flex>
        {isListError ? (
          <LoadingError
            message={t('There was an error loading annotations.')}
            onRetry={() => void refetchList()}
          />
        ) : isListLoading ? (
          <LoadingIndicator />
        ) : (
          <AnnotationsList
            rows={rows}
            colors={iconColors}
            empty={listEmptyState}
            isUpdating={isListUpdating}
            hasPrevious={hasPrevious}
            hasNext={hasNext}
            onPageChange={changePage}
            onReleaseClick={trackReleaseClick}
          />
        )}
      </Stack>
    </Fragment>
  );
}

// PageFilterBar only joins buttons that sit inside a div, and stretches its last
// child to at least 4rem. Keep the direction toggle at its own width instead.
const SortBar = styled(PageFilterBar)`
  && > [data-sort-direction] {
    min-width: 0;
    flex-grow: 0;
  }
`;
