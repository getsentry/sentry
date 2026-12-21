import styled from '@emotion/styled';

import {FiltersGrid} from 'sentry/components/replays/layout/filtersGrid';
import {SearchQueryBuilderProvider} from 'sentry/components/searchQueryBuilder/context';
import {t} from 'sentry/locale';
import {
  TraceItemSearchQueryBuilder,
  type TraceItemSearchQueryBuilderProps,
  type useTraceItemSearchQueryBuilderProps,
} from 'sentry/views/explore/components/traceItemSearchQueryBuilder';

import {OpenInLogsButton} from './openInLogsButton';

type Props = {
  searchQueryBuilderProps: TraceItemSearchQueryBuilderProps;
  searchQueryBuilderProviderProps: ReturnType<typeof useTraceItemSearchQueryBuilderProps>;
  replayId?: string;
};

const REPLAY_LOGS_PLACEHOLDER = t('Search on log levels, messages, and more');

export function OurLogFilters({
  replayId,
  searchQueryBuilderProps,
  searchQueryBuilderProviderProps,
}: Props) {
  return (
    <SearchQueryBuilderProvider
      {...searchQueryBuilderProviderProps}
      placeholder={REPLAY_LOGS_PLACEHOLDER}
    >
      <StyledFiltersGrid>
        <TraceItemSearchQueryBuilder {...searchQueryBuilderProps} />
        <OpenInLogsButton replayId={replayId} />
      </StyledFiltersGrid>
    </SearchQueryBuilderProvider>
  );
}

const StyledFiltersGrid = styled(FiltersGrid)`
  grid-template-columns: 1fr min-content;
`;
