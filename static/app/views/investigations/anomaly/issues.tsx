import {skipToken, useQuery} from '@tanstack/react-query';

import {InfoTip} from '@sentry/scraps/info';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Link, type LinkProps} from '@sentry/scraps/link';
import {Heading, Text} from '@sentry/scraps/text';

import {LoadingError} from 'sentry/components/loadingError';
import {Placeholder} from 'sentry/components/placeholder';
import {t, tn} from 'sentry/locale';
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

export function AnomalyIssues({anomaly}: {anomaly: Anomaly}) {
  const {signal, dimensionValue} = anomaly.evidence;
  const isNewIssue = signal === 'new_issue';
  const issueId =
    isNewIssue && dimensionValue && /^[1-9]\d*$/.test(dimensionValue)
      ? dimensionValue
      : null;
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
  function issueQuery(filter: string) {
    // An omitted environment parameter alone would include every environment.
    return [filter, release, !environment && '(!has:environment OR environment:"")']
      .filter(Boolean)
      .join(' AND ');
  }

  const issues = useQuery({
    ...apiOptions.as<{data: IssueRow[]}>()(
      '/organizations/$organizationIdOrSlug/events/',
      {
        path,
        query: {
          ...scope,
          start: period.start,
          end: period.end,
          query: issueQuery(issueId ? `issue.id:${issueId}` : 'has:issue.id'),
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
          query: issueQuery(`issue.id:[${ids}]`),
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
