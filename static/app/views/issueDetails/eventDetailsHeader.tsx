import {Fragment, lazy} from 'react';
import {css, useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {parseAsString, useQueryStates} from 'nuqs';

import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {getRelativeDate} from '@sentry/scraps/relativeTime';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {LazyLoad} from 'sentry/components/lazyLoad';
import {EnvironmentPageFilter} from 'sentry/components/pageFilters/environment/environmentPageFilter';
import {PageFilterBar} from 'sentry/components/pageFilters/pageFilterBar';
import {Placeholder} from 'sentry/components/placeholder';
import {
  TimeRangeSelector,
  TimeRangeSelectTrigger,
} from 'sentry/components/timeRangeSelector';
import {TourElement} from 'sentry/components/tours/components';
import {t, tct} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {getUtcDateString} from 'sentry/utils/dates';
import {getPeriod} from 'sentry/utils/duration/getPeriod';
import {getConfigForIssueType} from 'sentry/utils/issueTypeConfig';
import {pageFilterParsers} from 'sentry/utils/url/pageFilterParsers';

import {useEventQuery} from './hooks/useEventQuery';
import {ToggleSidebar} from './sidebar/toggleSidebar';
import {EventGraph} from './eventGraph';
import {IssueDetailsTour, IssueDetailsTourContext} from './issueDetailsTour';
import {IssueTagsPreview} from './issueTagsPreview';
import {LazyEventSearch} from './lazyEventSearch';
import {useGroupDefaultStatsPeriod} from './useGroupDefaultStatsPeriod';
import {useSyncDetectorDetails} from './useSyncDetectorDetails';
import {
  getGroupReprocessingStatus,
  ReprocessingStatus,
  useEnvironmentsFromUrl,
} from './utils';

const LazyMetricIssueChart = lazy(() =>
  import('./metricIssues/metricIssueChart').then(m => ({default: m.MetricIssueChart}))
);
const LazyIssueCronCheckTimeline = lazy(() =>
  import('./issueCronCheckTimeline').then(m => ({default: m.IssueCronCheckTimeline}))
);
const LazyIssueUptimeCheckTimeline = lazy(() =>
  import('./issueUptimeCheckTimeline').then(m => ({default: m.IssueUptimeCheckTimeline}))
);
const LazyOccurrenceSummary = lazy(() =>
  import('./occurrenceSummary').then(m => ({default: m.OccurrenceSummary}))
);

interface EventDetailsHeaderProps {
  group: Group;
  project: Project;
  event?: Event;
  showSidebarToggle?: boolean;
}

export function EventDetailsHeader({
  group,
  event,
  project,
  showSidebarToggle = true,
}: EventDetailsHeaderProps) {
  const [{statsPeriod, start, end, utc}, setQueryParams] = useQueryStates({
    cursor: parseAsString,
    query: parseAsString,
    statsPeriod: pageFilterParsers.statsPeriod,
    start: pageFilterParsers.start,
    end: pageFilterParsers.end,
    utc: pageFilterParsers.utc,
  });
  const theme = useTheme();
  const environments = useEnvironmentsFromUrl();
  const searchQuery = useEventQuery();
  const issueTypeConfig = getConfigForIssueType(group, project);
  const groupReprocessingStatus = getGroupReprocessingStatus(group);

  const hasSetStatsPeriod = statsPeriod || start || end;
  const defaultStatsPeriod = useGroupDefaultStatsPeriod(group, project);
  const shouldShowSinceFirstSeenOption = issueTypeConfig.defaultTimePeriod.sinceFirstSeen;
  const period = hasSetStatsPeriod
    ? getPeriod({start, end, period: statsPeriod})
    : defaultStatsPeriod;

  useSyncDetectorDetails({event, project});

  const searchText = t(
    'Filter %s\u2026',
    issueTypeConfig.customCopy.eventUnits.toLocaleLowerCase()
  );

  if (groupReprocessingStatus === ReprocessingStatus.REPROCESSING) {
    return null;
  }

  const searchBarEnabled = issueTypeConfig.header.filterBar.searchBar?.enabled !== false;

  return (
    <PageErrorBoundary mini message={t('There was an error loading the event filters')}>
      <Stack
        role="group"
        aria-description={t('Event filtering controls')}
        position="relative"
        gap="lg"
        background="secondary"
        paddingTop="lg"
        style={{paddingInline: `var(--issue-details-inset, ${theme.space['2xl']})`}}
      >
        {issueTypeConfig.header.filterBar.enabled && (
          <TourElement<IssueDetailsTour>
            tourContext={IssueDetailsTourContext}
            id={IssueDetailsTour.FILTERS}
            title={t('Narrow your focus')}
            description={t(
              'Filter to a specific environment, timeframe, tag value, or user to speed up debugging.'
            )}
            position="bottom-start"
          >
            {tp => (
              <div {...tp}>
                <Flex direction={{zero: 'column', sm: 'row'}} gap="sm">
                  <Grid
                    width="100%"
                    gap="sm"
                    columns={{zero: '1fr', xl: 'auto minmax(100px, 1fr) auto'}}
                    rows={`minmax(${theme.form.md.height}, auto)`}
                  >
                    <Container justifySelf={{zero: 'stretch', sm: 'start'}}>
                      <PageFilterBar>
                        <EnvironmentSelector
                          group={group}
                          event={event}
                          project={project}
                        />
                        <TimeRangeSelector
                          menuTitle={t('Filter Time Range')}
                          menuWidth={
                            shouldShowSinceFirstSeenOption ? 'fit-content' : undefined
                          }
                          start={period?.start}
                          end={period?.end}
                          utc={utc === 'true'}
                          relative={period?.statsPeriod}
                          relativeOptions={props => {
                            return {
                              ...props.arbitraryOptions,
                              // Always display arbitrary issue open period
                              ...(defaultStatsPeriod?.statsPeriod &&
                              shouldShowSinceFirstSeenOption
                                ? {
                                    [defaultStatsPeriod.statsPeriod]: t(
                                      'Last %s (since first seen)',
                                      getRelativeDate(group.firstSeen, {
                                        suffix: '',
                                        prefix: '',
                                      })
                                        .replace(/^a (?=\w+$)/, '1 ')
                                        .replace(/^an (?=\w+$)/, '1 ')
                                    ),
                                  }
                                : {}),
                              ...props.defaultOptions,
                            };
                          }}
                          onChange={change => {
                            setQueryParams(
                              {
                                cursor: null,
                                // If selecting the issue open period, remove the stats period query param
                                statsPeriod:
                                  change.relative === defaultStatsPeriod?.statsPeriod
                                    ? null
                                    : change.relative,
                                start: change.start
                                  ? getUtcDateString(change.start)
                                  : null,
                                end: change.end ? getUtcDateString(change.end) : null,
                                utc: change.utc ? 'true' : null,
                              },
                              {history: 'push'}
                            );
                          }}
                          trigger={triggerProps => (
                            <TimeRangeSelectTrigger
                              {...triggerProps}
                              style={{padding: `${theme.space.md} ${theme.space.lg}`}}
                            >
                              {period === defaultStatsPeriod &&
                              !defaultStatsPeriod.isMaxRetention &&
                              shouldShowSinceFirstSeenOption
                                ? tct('Since First Seen ([period])', {
                                    period: getRelativeDate(group.firstSeen, {
                                      suffix: '',
                                      prefix: '',
                                    })
                                      .replace(/^a (?=\w+$)/, '1 ')
                                      .replace(/^an (?=\w+$)/, '1 '),
                                  })
                                : triggerProps.children}
                            </TimeRangeSelectTrigger>
                          )}
                        />
                      </PageFilterBar>
                    </Container>
                    {searchBarEnabled && (
                      <LazyEventSearch
                        group={group}
                        handleSearch={query => {
                          setQueryParams({query, cursor: null});
                        }}
                        environments={environments}
                        query={searchQuery}
                        queryBuilderProps={{
                          disallowFreeText: true,
                          placeholder: searchText,
                          label: searchText,
                        }}
                      />
                    )}
                  </Grid>
                  {showSidebarToggle && <ToggleSidebar />}
                </Flex>
              </div>
            )}
          </TourElement>
        )}
        {issueTypeConfig.header.graph.enabled && (
          <Flex
            direction={{zero: 'column', md: 'row'}}
            gap={{zero: 'sm', md: 'lg'}}
            css={cssTheme => css`
              & > * {
                background: ${cssTheme.tokens.background.primary};
                border-radius: ${cssTheme.radius.md};
                border: 1px solid ${cssTheme.tokens.border.primary};
              }
            `}
          >
            {issueTypeConfig.header.graph.type === 'discover-events' && (
              <EventGraph
                event={event}
                group={group}
                showReleasesAs="bubble"
                style={{flex: 1}}
              />
            )}
            {issueTypeConfig.header.graph.type === 'detector-history' && (
              <LazyLoad
                LazyComponent={LazyMetricIssueChart}
                loadingFallback={<Placeholder height="180px" style={{flex: 1}} />}
                group={group}
                event={event}
              />
            )}
            {issueTypeConfig.header.graph.type === 'uptime-checks' && (
              <LazyLoad
                LazyComponent={LazyIssueUptimeCheckTimeline}
                loadingFallback={<Placeholder height="100px" style={{flex: 1}} />}
                group={group}
              />
            )}
            {issueTypeConfig.header.graph.type === 'cron-checks' && (
              <LazyLoad
                LazyComponent={LazyIssueCronCheckTimeline}
                loadingFallback={<Placeholder height="104px" style={{flex: 1}} />}
                group={group}
              />
            )}
            {issueTypeConfig.header.tagDistribution.enabled && (
              <IssueTagsPreview
                groupId={group.id}
                environments={environments}
                project={project}
              />
            )}
          </Flex>
        )}
        {issueTypeConfig.header.occurrenceSummary.enabled && (
          <OccurrenceSummarySection group={group} event={event} />
        )}
      </Stack>
    </PageErrorBoundary>
  );
}

function EnvironmentSelector({group, event, project}: EventDetailsHeaderProps) {
  const issueTypeConfig = getConfigForIssueType(group, project);
  const isFixedEnvironment = issueTypeConfig.header.filterBar.fixedEnvironment;

  const theme = useTheme();
  const style = {padding: `${theme.space.md} ${theme.space.lg}`};

  if (isFixedEnvironment) {
    const detectorEnvironment =
      event?.occurrence?.evidenceData?.dataSources?.[0]?.queryObj?.snubaQuery
        ?.environment;
    const eventEnvironment = event?.tags?.find(tag => tag.key === 'environment')?.value;
    return (
      <EnvironmentPageFilter
        disabled
        triggerProps={{
          label: eventEnvironment ?? detectorEnvironment ?? t('All Envs'),
          title: t('This issue only occurs in a single environment'),
          style,
        }}
      />
    );
  }

  return <EnvironmentPageFilter triggerProps={{style}} />;
}

function LazyOccurrenceSummarySection(props: {
  group: Group;
  className?: string;
  event?: Event;
}) {
  // LazyLoad rather than a bare Suspense: its error boundary keeps a failed
  // chunk from taking the whole header down with it. The summary renders
  // nothing for most events, so an empty fallback avoids a spinner flash.
  return (
    <LazyLoad
      LazyComponent={LazyOccurrenceSummary}
      loadingFallback={<Fragment />}
      {...props}
    />
  );
}

const OccurrenceSummarySection = styled(LazyOccurrenceSummarySection)`
  white-space: unset;
  background: ${p => p.theme.tokens.background.primary};
  padding: ${p => p.theme.space.lg};
  border-radius: ${p => p.theme.radius.md};
  border: 1px solid ${p => p.theme.tokens.border.transparent.neutral.muted};
`;

const PageErrorBoundary = styled(ErrorBoundary)`
  margin: 0;
  border: 0px solid ${p => p.theme.tokens.border.transparent.neutral.muted};
  border-width: 0 1px 1px 0;
  border-radius: 0;
  padding: ${p => p.theme.space.lg}
    var(--issue-details-inset, ${p => p.theme.space['2xl']});
`;
