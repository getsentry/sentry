import {IconSort} from '@sentry/icons/sort';

import {Button} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Heading, Text} from '@sentry/scraps/text';

import {ANNOTATION_CATEGORIES} from 'sentry/components/charts/annotations/kinds';
import type {AnnotationItem} from 'sentry/components/charts/annotations/types';
import {Count} from 'sentry/components/count';
import {t, tn} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {DroppedDataAnalyticsSource} from 'sentry/utils/analytics/exploreAnalyticsEvents';
import type {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useOrganization} from 'sentry/utils/useOrganization';

import {AnnotationsList} from './annotationsList';
import {
  useAnnotationListRows,
  type AnnotationListSort,
  type AnnotationListSortDirection,
} from './useAnnotationListRows';

interface AnnotationsPanelProps {
  dataset: DiscoverDatasets;
  items: readonly AnnotationItem[];
  source: DroppedDataAnalyticsSource;
}

export function AnnotationsPanel({items, dataset, source}: AnnotationsPanelProps) {
  const organization = useOrganization();
  const {
    rows,
    page,
    pageCount,
    total,
    categoryCounts,
    selectedTypes,
    sort,
    direction,
    setPage,
    setTypes,
    setSort,
  } = useAnnotationListRows(items);

  const categories = categoryCounts.map(({category}) => category);
  const selectedCategories = selectedTypes
    ? categories.filter(category => selectedTypes.includes(category))
    : categories;
  const isEverythingSelected = selectedCategories.length === categories.length;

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

  return (
    <Stack flex="1" gap="xl" padding="2xl">
      <Heading as="h3" size="lg">
        {tn('%s annotation', '%s annotations', total)}
      </Heading>
      {categories.length > 0 && (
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
                leadingItems: <CategoryIcon size="xs" />,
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
      )}
      <AnnotationsList
        rows={rows}
        page={page}
        pageCount={pageCount}
        isFiltered={!isEverythingSelected}
        onPageChange={setPage}
      />
    </Stack>
  );
}
