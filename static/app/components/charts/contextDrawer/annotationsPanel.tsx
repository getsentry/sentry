import {Fragment, useState} from 'react';
import {IconSort} from '@sentry/icons/sort';
import {useQueryStates} from 'nuqs';

import {Button} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {EmptyState} from '@sentry/scraps/emptyState';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Heading, Text} from '@sentry/scraps/text';
import {useResolvedTheme} from '@sentry/scraps/theme';

import {ANNOTATION_CATEGORIES} from 'sentry/components/charts/annotations/kinds';
import type {AnnotationItem} from 'sentry/components/charts/annotations/types';
import {usePageFilterDates} from 'sentry/components/checkInTimeline/hooks/useMonitorDates';
import {Count} from 'sentry/components/count';
import {t, tn} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {DroppedDataAnalyticsSource} from 'sentry/utils/analytics/exploreAnalyticsEvents';
import {defined} from 'sentry/utils/defined';
import type {DiscoverDatasets} from 'sentry/utils/discover/types';
import {intervalToMilliseconds} from 'sentry/utils/duration/intervalToMilliseconds';
import {useOrganization} from 'sentry/utils/useOrganization';

import {getAnnotationCategoryColors} from './annotationCategoryColors';
import {
  ANNOTATION_FOCUS_PARSERS,
  AnnotationsChart,
  getAnnotationBucket,
} from './annotationsChart';
import {AnnotationsList} from './annotationsList';
import {
  useAnnotationListRows,
  type AnnotationListSort,
  type AnnotationListSortDirection,
} from './useAnnotationListRows';

interface AnnotationsPanelProps {
  dataset: DiscoverDatasets;
  interval: string;
  items: readonly AnnotationItem[];
  source: DroppedDataAnalyticsSource;
}

export function AnnotationsPanel({
  items,
  dataset,
  interval,
  source,
}: AnnotationsPanelProps) {
  const theme = useResolvedTheme();
  const organization = useOrganization();
  const {since, until} = usePageFilterDates();
  const timeRange = {start: since.getTime(), end: until.getTime()};
  const [hoveredBucket, setHoveredBucket] = useState<number | null>(null);
  const bucketOf = (item: AnnotationItem) =>
    getAnnotationBucket(item.start, intervalToMilliseconds(interval), timeRange);
  const [{contextStart, contextEnd}] = useQueryStates(ANNOTATION_FOCUS_PARSERS);
  const isSelected =
    defined(contextStart) && defined(contextEnd)
      ? (item: AnnotationItem) => {
          const bucket = bucketOf(item);
          return bucket >= contextStart && bucket < contextEnd;
        }
      : undefined;
  const {
    chartItems,
    rows,
    page,
    pageCount,
    categoryCounts,
    selectedTypes,
    sort,
    direction,
    setPage,
    setTypes,
    setSort,
  } = useAnnotationListRows(items, isSelected);

  const categories = categoryCounts.map(({category}) => category);
  const selectedCategories = selectedTypes
    ? categories.filter(category => selectedTypes.includes(category))
    : categories;
  const isEverythingSelected = selectedCategories.length === categories.length;
  const categoryColors = getAnnotationCategoryColors(theme);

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
  const directionToggleLabel =
    direction === 'desc' ? t('Sort ascending') : t('Sort descending');

  if (items.length === 0) {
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
      <Stack background="primary" padding="xl 3xl lg" gap="md">
        <Stack gap="sm">
          <Heading as="h2" size="lg">
            {tn('%s annotation', '%s annotations', chartItems.length)}
          </Heading>
          <Text size="sm">
            {t('Your releases, flag changes, and filters are listed below.')}
          </Text>
        </Stack>
        <AnnotationsChart
          items={chartItems}
          colors={categoryColors}
          interval={interval}
          timeRange={timeRange}
          hoveredBucket={hoveredBucket}
        />
      </Stack>
      <Stack flex="1" gap="xl" background="secondary" padding="2xl 3xl">
        <Flex align="center" justify="between" gap="md">
          <CompactSelect
            multiple
            size="sm"
            value={selectedCategories}
            options={categoryCounts.map(({category, count}) => {
              const {label, icon: CategoryIcon} = ANNOTATION_CATEGORIES[category];
              return {
                value: category,
                label,
                leadingItems: (
                  <CategoryIcon size="xs" style={{color: categoryColors[category]}} />
                ),
                trailingItems: (
                  <Text variant="muted" size="sm">
                    <Count value={count} />
                  </Text>
                ),
              };
            })}
            onChange={options => {
              const nextCategories = options.map(option => option.value);
              setTypes(
                nextCategories.length === categories.length ? null : nextCategories
              );
              trackAnalytics('explore.chart_context.annotation_types_changed', {
                organization,
                dataset,
                source,
                categories: nextCategories,
              });
            }}
            trigger={triggerProps => (
              <OverlayTrigger.Button {...triggerProps}>
                {isEverythingSelected ? t('All Annotations') : triggerProps.children}
              </OverlayTrigger.Button>
            )}
          />
          <Flex align="center" gap="xs">
            <CompactSelect
              size="sm"
              value={sort}
              options={[
                {value: 'time', label: t('Time')},
                {value: 'kind', label: t('Kind')},
              ]}
              onChange={option => changeSort(option.value, direction)}
              trigger={triggerProps => (
                <OverlayTrigger.Button {...triggerProps} prefix={t('Sort by')} />
              )}
            />
            <Button
              size="sm"
              icon={<IconSort />}
              aria-label={directionToggleLabel}
              tooltipProps={{title: directionToggleLabel}}
              onClick={() => changeSort(sort, direction === 'desc' ? 'asc' : 'desc')}
            />
          </Flex>
        </Flex>
        {rows.length > 0 && (
          <AnnotationsList
            rows={rows}
            colors={categoryColors}
            page={page}
            pageCount={pageCount}
            onPageChange={setPage}
            onRowHover={item => setHoveredBucket(item ? bucketOf(item) : null)}
          />
        )}
      </Stack>
    </Fragment>
  );
}
