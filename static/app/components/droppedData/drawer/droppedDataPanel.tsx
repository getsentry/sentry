import {Fragment, useState} from 'react';
import {useTheme} from '@emotion/react';

import {Button} from '@sentry/scraps/button';
import {EmptyState} from '@sentry/scraps/emptyState';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Separator} from '@sentry/scraps/separator';
import {Heading} from '@sentry/scraps/text';

import {
  droppedEventsToOutcomeGroups,
  filterDroppedEventsByKind,
  type AskSeerHandler,
  type DroppedOutcomeFilter as DroppedOutcomeFilterValue,
} from 'sentry/components/droppedData/outcomeSections';
import {
  useDroppedData,
  type UseDroppedDataParams,
} from 'sentry/components/droppedData/useDroppedData';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {PageFilterBar} from 'sentry/components/pageFilters/pageFilterBar';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {DroppedDataAnalyticsSource} from 'sentry/utils/analytics/exploreAnalyticsEvents';
import {useOrganization} from 'sentry/utils/useOrganization';

import {DroppedDataChart} from './droppedDataChart';
import {DroppedDataOutcomeList} from './droppedDataOutcomeList';
import {DroppedOutcomeFilter} from './droppedOutcomeFilter';
import {
  getOutcomeColors,
  isOutcomeSelected,
  type OutcomeSelection,
} from './outcomeColors';

interface DroppedDataPanelProps extends UseDroppedDataParams {
  onOutcomeFilterChange: (filter: DroppedOutcomeFilterValue) => void;
  outcomeFilter: DroppedOutcomeFilterValue;
  source: DroppedDataAnalyticsSource;
  onAskSeer?: AskSeerHandler;
}

export function DroppedDataPanel({
  dataset,
  interval,
  projects,
  outcomeFilter,
  source,
  onAskSeer,
  onOutcomeFilterChange,
}: DroppedDataPanelProps) {
  const theme = useTheme();
  const organization = useOrganization();
  const {droppedEvents, acceptedEvents, isPending, isError, refetch} = useDroppedData({
    dataset,
    interval,
    projects,
  });

  const [outcomeSelection, setOutcomeSelection] = useState<OutcomeSelection>({});

  const filtered = filterDroppedEventsByKind(droppedEvents ?? [], outcomeFilter);
  const hasExpectedDrops = filtered.droppedEvents.length < (droppedEvents?.length ?? 0);
  const groups = droppedEventsToOutcomeGroups(
    droppedEvents ?? [],
    acceptedEvents ?? [],
    filtered.scope
  );
  // Colored from every outcome so colors stay stable when the filter changes.
  const outcomeColors = getOutcomeColors(
    (droppedEvents ?? []).map(event => event.outcome),
    theme
  );
  const pickedUnintentional = groups.unintentional.filter(section =>
    filtered.isPicked(`unexpected:${section.outcome}`)
  );
  const pickedIntentional = groups.intentional.filter(section =>
    filtered.isPicked(`expected:${section.outcome}`)
  );

  const changeOutcomeFilter = (nextFilter: DroppedOutcomeFilterValue) => {
    onOutcomeFilterChange(nextFilter);
    trackAnalytics('explore.dropped_data.outcome_filter_changed', {
      organization,
      dataset,
      source,
      kinds: nextFilter === 'unexpected' ? [] : [...nextFilter],
      scope:
        nextFilter === 'unexpected'
          ? 'unexpected'
          : nextFilter.length === 0
            ? 'all'
            : 'custom',
    });
  };

  if (isError) {
    return (
      <Container padding="xl 2xl">
        <LoadingError
          message={t('There was an error loading dropped events.')}
          onRetry={() => void refetch()}
        />
      </Container>
    );
  }

  if (isPending) {
    return (
      <Container padding="xl 2xl">
        <LoadingIndicator />
      </Container>
    );
  }

  if (filtered.droppedEvents.length === 0) {
    return (
      <Container padding="xl 2xl">
        {hasExpectedDrops ? (
          <EmptyState
            title={t('No unexpected drops.')}
            description={t(
              'All events dropped in this time range were expected, like sampling and inbound filters.'
            )}
            action={
              <Button size="sm" onClick={() => onOutcomeFilterChange([])}>
                {t('Show all drops')}
              </Button>
            }
          />
        ) : (
          <EmptyState
            title={t('No dropped or filtered events.')}
            description={t('Nothing was dropped or filtered in this time range.')}
          />
        )}
      </Container>
    );
  }

  return (
    <Fragment>
      <Container background="primary" padding="xl 2xl lg">
        <DroppedDataChart
          droppedEvents={filtered.droppedEvents}
          colors={outcomeColors}
          dataset={dataset}
          hasAskSeer={onAskSeer !== undefined}
          selection={outcomeSelection}
          onSelectionChange={nextSelection => {
            for (const [outcome, selected] of Object.entries(nextSelection)) {
              if (isOutcomeSelected(outcomeSelection, outcome) !== selected) {
                trackAnalytics('explore.dropped_data.legend_outcome_toggled', {
                  organization,
                  dataset,
                  source,
                  outcome,
                  selected,
                });
              }
            }
            setOutcomeSelection(nextSelection);
          }}
        />
      </Container>
      <Stack flex="1" gap="2xl" background="secondary" padding="2xl">
        <Flex>
          <PageFilterBar size="sm">
            <DroppedOutcomeFilter
              colors={outcomeColors}
              droppedEvents={droppedEvents ?? []}
              value={outcomeFilter}
              onChange={changeOutcomeFilter}
            />
          </PageFilterBar>
        </Flex>
        {pickedUnintentional.length > 0 && (
          <Stack gap="xl">
            <Container padding="0 xl">
              <Heading as="h3" size="xl">
                {t('Unexpected Drops')}
              </Heading>
            </Container>
            <DroppedDataOutcomeList
              sections={pickedUnintentional}
              onAskSeer={onAskSeer}
            />
          </Stack>
        )}
        {pickedIntentional.length > 0 && (
          <Stack gap="xl">
            <Stack gap="2xl">
              <Separator orientation="horizontal" borderColor="primary" />
              <Container padding="0 xl">
                <Heading as="h3" size="xl">
                  {t('Expected Drops')}
                </Heading>
              </Container>
            </Stack>
            <DroppedDataOutcomeList sections={pickedIntentional} onAskSeer={onAskSeer} />
          </Stack>
        )}
      </Stack>
    </Fragment>
  );
}
