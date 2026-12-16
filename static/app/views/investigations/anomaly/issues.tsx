import {Fragment} from 'react';
import {skipToken, useQuery} from '@tanstack/react-query';

import {DateTime, formatDateTime} from '@sentry/scraps/dateTime';
import {InfoTip} from '@sentry/scraps/info';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Link, type LinkProps} from '@sentry/scraps/link';
import {Heading, Text} from '@sentry/scraps/text';
import {useResolvedTheme} from '@sentry/scraps/theme';

import {BaseChart} from 'sentry/components/charts/baseChart';
import {markLine} from 'sentry/components/charts/components/markLine';
import {createBarSeries} from 'sentry/components/charts/series/barSeries';
import {LoadingError} from 'sentry/components/loadingError';
import {Placeholder} from 'sentry/components/placeholder';
import {t, tn} from 'sentry/locale';
import type {EventsStats} from 'sentry/types/organization';
import {escapeDoubleQuotes} from 'sentry/utils';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {RateUnit} from 'sentry/utils/discover/fields';
import {formatRate, MINUTE} from 'sentry/utils/formatters';
import {escapeFilterValue} from 'sentry/utils/tokenizeSearch';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {Anomaly} from './types';

type IssueCount = {'count()': number; 'issue.id': number | string};

type IssueRow = IssueCount & {
  'any(title)': string | null;
  'count_unique(user)': number | null;
  issue: string;
};

type DetectionWindow = {
  end: string;
  minutes: number;
  previousStart: string;
  start: string;
};

function detectionWindow({detectedAt, evidence}: Anomaly): DetectionWindow | null {
  if (!detectedAt || !evidence.startedAt) {
    return null;
  }
  const start = Date.parse(evidence.startedAt);
  // Both timestamps name minute buckets. Include the entire firing minute.
  const end = Date.parse(detectedAt) + MINUTE;
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) {
    return null;
  }
  return {
    start: new Date(start).toISOString(),
    end: new Date(end).toISOString(),
    previousStart: new Date(start - (end - start)).toISOString(),
    minutes: (end - start) / MINUTE,
  };
}

function leadIssueId({signal, dimensionValue}: Anomaly['evidence']) {
  return signal === 'new_issue' && dimensionValue && /^[1-9]\d*$/.test(dimensionValue)
    ? dimensionValue
    : null;
}

function issueQuery(filter: string, environment: string, release?: string) {
  // An omitted environment parameter alone would include every environment.
  return [filter, release, !environment && '(!has:environment OR environment:"")']
    .filter(Boolean)
    .join(' AND ');
}

export function AffectedUsers({anomaly}: {anomaly: Anomaly}) {
  const period = detectionWindow(anomaly);
  const issueId = leadIssueId(anomaly.evidence);
  if (!period || !issueId) {
    return null;
  }
  return <AffectedUsersChart anomaly={anomaly} period={period} issueId={issueId} />;
}

function AffectedUsersChart({
  anomaly,
  period,
  issueId,
}: {
  anomaly: Anomaly;
  issueId: string;
  period: DetectionWindow;
}) {
  const {slug} = useOrganization();
  const theme = useResolvedTheme();
  // Match the bounded replay window, not the time at which this page was opened.
  const detected = Date.parse(period.end) - MINUTE;
  const end = detected + 30 * MINUTE;
  const start = Math.max(Date.parse(period.start) - 30 * MINUTE, end - 90 * MINUTE);
  const {data, dataUpdatedAt, isLoading, error, refetch} = useQuery({
    ...apiOptions.as<EventsStats>()(
      '/organizations/$organizationIdOrSlug/events-stats/',
      {
        path: {organizationIdOrSlug: slug},
        query: {
          dataset: 'errors',
          project: anomaly.projectId,
          environment: anomaly.environment || undefined,
          query: issueQuery(`issue.id:${issueId}`, anomaly.environment),
          start: new Date(start).toISOString(),
          end: new Date(end).toISOString(),
          interval: '1m',
          yAxis: 'count_unique(user)',
        },
        staleTime: MINUTE,
      }
    ),
    refetchInterval: ({state}) =>
      !state.error && state.dataUpdatedAt < end + 2 * MINUTE ? MINUTE : false,
    retry: false,
  });
  if (isLoading) {
    return <Placeholder height="180px" />;
  }
  if (error) {
    return (
      <LoadingError message={t('Could not load affected users.')} onRetry={refetch} />
    );
  }
  const points: Array<[number, number]> = [];
  let peak: {time: number; users: number} | undefined;
  for (const [timestamp, bucket] of data?.data ?? []) {
    const time = timestamp * 1000;
    // Events stats can zero-fill future buckets. Leave them blank until they close.
    if (time + MINUTE > dataUpdatedAt) {
      break;
    }
    const users = bucket[0]?.count ?? 0;
    points.push([time, users]);
    if (users > (peak?.users ?? 0)) {
      peak = {time, users};
    }
  }
  const label = t('Unique users per minute');
  const marker = theme.tokens.dataviz.semantic.bad;
  return (
    <Stack gap="sm">
      <Flex align="center" wrap="wrap" gap="sm">
        <Heading as="h3" size="md">
          {t('Affected users')}
        </Heading>
        <InfoTip
          title={t(
            'Each minute counts distinct users of the lead issue. A user can appear in more than one minute.'
          )}
        />
        <Text size="sm" variant="muted">
          <DateTime date={start} /> – <DateTime date={end} />
        </Text>
      </Flex>
      {peak ? (
        <Fragment>
          <Text size="sm" variant="muted">
            {label} · {t('Peak: %s', peak.users)}
          </Text>
          <Container
            role="img"
            aria-label={t(
              'Unique users per minute for the lead issue. Peak: %s at %s. Detected at %s.',
              peak.users,
              formatDateTime(peak.time),
              formatDateTime(detected)
            )}
          >
            <Container aria-hidden>
              <BaseChart
                height={180}
                animation={false}
                isGroupedByDate
                showTimeInTooltip
                start={new Date(start)}
                end={new Date(end)}
                grid={{top: 24, bottom: 4, right: 16}}
                xAxis={{min: start, max: end, splitNumber: 4}}
                yAxis={{min: 0, minInterval: 1, splitNumber: 4}}
                tooltip={{trigger: 'axis'}}
                series={[
                  createBarSeries({
                    name: label,
                    data: points,
                    color: theme.tokens.content.accent,
                    markLine: markLine({
                      silent: true,
                      label: {show: true, formatter: t('Detected'), color: marker},
                      lineStyle: {color: marker, type: 'dashed', width: 1},
                      data: [{xAxis: detected}],
                    }),
                  }),
                ]}
              />
            </Container>
          </Container>
        </Fragment>
      ) : (
        <Text variant="muted">
          {t('No user counts available for the lead issue in this window.')}
        </Text>
      )}
    </Stack>
  );
}

export function AnomalyIssues({anomaly}: {anomaly: Anomaly}) {
  const {signal, dimensionValue} = anomaly.evidence;
  const isNewIssue = signal === 'new_issue';
  const issueId = leadIssueId(anomaly.evidence);
  const period = detectionWindow(anomaly);
  const missingDimension =
    (isNewIssue && !issueId) || (signal === 'errors_by_release' && !dimensionValue);

  return (
    <Stack gap="lg">
      <Flex align="center" gap="xs">
        <Heading as="h2" size="xl">
          {isNewIssue ? t('Lead issue') : t('Issues during detection')}
        </Heading>
        <InfoTip
          title={
            isNewIssue
              ? t(
                  'Errors and users for the first issue in the detected group, from onset through detection. Rates compare with the preceding period of the same length.'
                )
              : t(
                  'Most frequent error issues in this project and environment from onset through detection, compared with the preceding period of the same length. These issues may be unrelated to the anomaly.'
                )
          }
        />
      </Flex>
      {period && !missingDimension ? (
        <IssueResults anomaly={anomaly} period={period} issueId={issueId} />
      ) : (
        <Text variant="muted">{t('Issue data is unavailable for this anomaly.')}</Text>
      )}
    </Stack>
  );
}

function IssueResults({
  anomaly,
  issueId,
  period,
}: {
  anomaly: Anomaly;
  issueId: string | null;
  period: DetectionWindow;
}) {
  const organization = useOrganization();
  const path = {organizationIdOrSlug: organization.slug};
  const {environment, evidence, projectId} = anomaly;
  const release =
    evidence.signal === 'errors_by_release' && evidence.dimensionValue
      ? `release:"${escapeDoubleQuotes(escapeFilterValue(evidence.dimensionValue))}"`
      : undefined;
  const scope = {
    dataset: 'errors',
    project: projectId,
    environment: environment || undefined,
    per_page: 3,
  };

  const issues = useQuery({
    ...apiOptions.as<{data: IssueRow[]}>()(
      '/organizations/$organizationIdOrSlug/events/',
      {
        path,
        query: {
          ...scope,
          start: period.start,
          end: period.end,
          query: issueQuery(
            issueId ? `issue.id:${issueId}` : 'has:issue.id',
            environment,
            release
          ),
          // Grouping by title would split a single issue across multiple rows.
          field: ['issue.id', 'issue', 'any(title)', 'count()', 'count_unique(user)'],
          sort: '-count',
        },
        staleTime: 60_000,
      }
    ),
    retry: false,
  });
  const rows = issues.data?.data;
  // Compare these same issues, not the top issues from the previous period.
  const ids = rows?.map(row => row['issue.id']).join(',');
  const previous = useQuery({
    ...apiOptions.as<{data: IssueCount[]}>()(
      '/organizations/$organizationIdOrSlug/events/',
      {
        path: ids ? path : skipToken,
        query: {
          ...scope,
          start: period.previousStart,
          end: period.start,
          query: issueQuery(`issue.id:[${ids}]`, environment, release),
          field: ['issue.id', 'count()'],
        },
        staleTime: 60_000,
      }
    ),
    retry: false,
  });

  if (issues.isPending) {
    return <Placeholder height="76px" />;
  }
  if (!rows) {
    return (
      <LoadingError message={t('Could not load issues.')} onRetry={issues.refetch} />
    );
  }
  if (rows.length === 0) {
    return (
      <Text variant="muted">
        {issueId
          ? t(
              'No events found for the lead issue in this window. Other issues with the same title may have triggered detection.'
            )
          : t('No errors found during detection.')}
      </Text>
    );
  }

  return (
    <Stack gap="md">
      {rows.map(row => {
        const id = String(row['issue.id']);
        const before = previous.data?.data.find(item => String(item['issue.id']) === id);
        return (
          <AnomalyIssueCard
            key={id}
            shortId={row.issue === 'unknown' ? t('Issue #%s', id) : row.issue}
            title={row['any(title)']}
            rate={row['count()'] / period.minutes}
            previousRate={
              previous.isSuccess ? (before?.['count()'] ?? 0) / period.minutes : undefined
            }
            users={row['count_unique(user)']}
            to={{
              pathname: `/organizations/${organization.slug}/issues/${id}/`,
              query: {environment, start: period.start, end: period.end, query: release},
            }}
          />
        );
      })}
      {previous.isError && (
        <Text size="sm" variant="muted">
          {t('Previous rates are unavailable.')}
        </Text>
      )}
    </Stack>
  );
}

export function AnomalyIssueCard({
  shortId,
  title,
  rate,
  previousRate,
  users,
  to,
}: {
  rate: number;
  shortId: string;
  title: string | null;
  to: LinkProps['to'];
  users: number | null;
  previousRate?: number;
}) {
  const current = formatRate(rate, RateUnit.PER_MINUTE);
  return (
    <Stack borderColor="primary" radius="lg" padding="xl" gap="xs">
      <Text bold wordBreak="break-word">
        <Link to={to}>
          {shortId}
          {title && ` · ${title}`}
        </Link>
      </Text>
      <Text size="sm" variant="muted" tabular>
        {previousRate === undefined
          ? current
          : t('%s (was %s)', current, formatRate(previousRate, RateUnit.PER_MINUTE))}
        {', '}
        {users === null ? t('User count unavailable') : tn('%s user', '%s users', users)}
      </Text>
    </Stack>
  );
}
