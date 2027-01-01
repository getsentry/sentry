import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';

import {Tag} from '@sentry/scraps/badge';
import {DateTime} from '@sentry/scraps/dateTime';
import {InfoText} from '@sentry/scraps/info';
import {ExternalLink, Link} from '@sentry/scraps/link';
import {COL_WIDTH_UNDEFINED} from '@sentry/scraps/table';
import {Tooltip} from '@sentry/scraps/tooltip';

import {Duration} from 'sentry/components/duration';
import {Placeholder} from 'sentry/components/placeholder';
import {DataGrid, type GridColumnOrder} from 'sentry/components/tables/dataGrid';
import {t, tct, tn} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {getShortEventId} from 'sentry/utils/events';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useSpans} from 'sentry/views/insights/common/queries/useDiscover';
import {
  reasonToText,
  statusToText,
  tickStyle,
} from 'sentry/views/insights/uptime/timelineConfig';

import type {UptimeCheck} from './types';
import {CheckStatus} from './types';

type Props = {traceSampling: boolean; uptimeChecks: UptimeCheck[]};

type ColumnKey =
  | 'traceItemId'
  | 'timestamp'
  | 'checkStatus'
  | 'httpStatusCode'
  | 'durationMs'
  | 'regionName'
  | 'traceId';

/**
 * This value is used when a trace was not recorded since the field is required.
 * It will never link to trace, so omit the row to avoid confusion.
 */
const EMPTY_TRACE = '00000000000000000000000000000000';

const emptyCell = '\u2014';

/**
 * The number of system uptime spans that are always recorded for each uptime check.
 */
const SYSTEM_UPTIME_SPAN_COUNT = 7;

export function UptimeChecksGrid({traceSampling, uptimeChecks}: Props) {
  const traceIds = uptimeChecks?.map(check => check.traceId) ?? [];

  const {data: spanCounts, isPending: spanCountLoading} = useSpans(
    {
      // One grouped row per trace. A fixed page size drops counts for the rest
      // of the checks and labels those traces as system-spans-only.
      limit: traceIds.length,
      enabled: traceIds.length > 0,
      search: `trace:[${traceIds.join(',')}]`,
      fields: ['trace', 'count()'],
      // Ignore the cursor parameter, since we use that on this page to
      // paginate the checks table.
      noPagination: true,
    },
    'api.uptime-checks-grid'
  );

  const traceSpanCounts = spanCountLoading
    ? undefined
    : Object.fromEntries(
        traceIds.map(traceId => [
          traceId,
          Number(spanCounts.find(row => row.trace === traceId)?.['count()'] ?? 0),
        ])
      );

  return (
    <DataGrid
      emptyMessage={t('No matching uptime checks found')}
      data={uptimeChecks}
      fit="max-content"
      columnOrder={[
        {key: 'traceItemId', width: 95, name: t('ID')},
        {key: 'timestamp', width: COL_WIDTH_UNDEFINED, name: t('Timestamp')},
        {key: 'checkStatus', width: COL_WIDTH_UNDEFINED, name: t('Status')},
        {key: 'httpStatusCode', width: COL_WIDTH_UNDEFINED, name: t('HTTP Code')},
        {key: 'durationMs', width: COL_WIDTH_UNDEFINED, name: t('Duration')},
        {key: 'regionName', width: COL_WIDTH_UNDEFINED, name: t('Region')},
        {key: 'traceId', width: COL_WIDTH_UNDEFINED, name: t('Trace')},
      ]}
      grid={{
        renderBodyCell: (column, dataRow) => (
          <CheckInBodyCell
            column={column as GridColumnOrder<ColumnKey>}
            traceSampling={traceSampling}
            check={dataRow}
            spanCount={traceSpanCounts?.[dataRow.traceId]}
          />
        ),
      }}
    />
  );
}

function CheckInBodyCell({
  check,
  column,
  spanCount,
  traceSampling,
}: {
  check: UptimeCheck;
  column: GridColumnOrder<ColumnKey>;
  spanCount: number | undefined;
  traceSampling: boolean;
}) {
  const theme = useTheme();
  const organization = useOrganization();

  const {
    timestamp,
    scheduledCheckTime,
    durationMs,
    checkStatus,
    httpStatusCode,
    redirectStatusCodes = [],
    checkStatusReason,
    traceId,
  } = check;

  if (check[column.key] === undefined) {
    return <Cell />;
  }

  const isMiss = checkStatus === CheckStatus.MISSED_WINDOW;

  switch (column.key) {
    case 'timestamp': {
      return (
        <TimeCell>
          <Tooltip
            maxWidth={300}
            title={t('Checked at %s', <DateTime date={timestamp} precision="second" />)}
          >
            <DateTime date={scheduledCheckTime} showTimezone />
          </Tooltip>
        </TimeCell>
      );
    }
    case 'durationMs':
      if (isMiss) {
        return <Cell>{emptyCell}</Cell>;
      }
      return (
        <Cell>
          <Duration seconds={durationMs / 1000} abbreviation exact />
        </Cell>
      );
    case 'httpStatusCode': {
      if (isMiss) {
        return <Cell>{emptyCell}</Cell>;
      }
      if (httpStatusCode === null) {
        return <Cell style={{color: theme.tokens.content.secondary}}>{t('None')}</Cell>;
      }
      return (
        <Cell>
          {httpStatusCode}
          {redirectStatusCodes.length > 0 && (
            <InfoText
              variant="muted"
              title={[...redirectStatusCodes, httpStatusCode].join(' → ')}
            >
              {tn('%s redirect', '%s redirects', redirectStatusCodes.length)}
            </InfoText>
          )}
        </Cell>
      );
    }
    case 'checkStatus': {
      const color =
        tickStyle(theme)[checkStatus].labelColor ?? theme.tokens.content.primary;
      const checkStatusReasonLabel = checkStatusReason
        ? reasonToText[checkStatusReason](check)
        : null;
      return (
        <StatusCell color={color}>
          {statusToText[checkStatus]}{' '}
          {checkStatusReasonLabel && t('(%s)', checkStatusReasonLabel)}
        </StatusCell>
      );
    }
    case 'traceItemId': {
      if (isMiss || traceId === EMPTY_TRACE) {
        return <Cell>{emptyCell}</Cell>;
      }

      return (
        <Cell>
          <Link
            to={getUptimeTraceLink({
              organization,
              timestamp,
              traceId,
              targetId: check.traceItemId,
            })}
          >
            {getShortEventId(check.traceItemId)}
          </Link>
        </Cell>
      );
    }
    case 'traceId': {
      if (isMiss || traceId === EMPTY_TRACE) {
        return <Cell>{emptyCell}</Cell>;
      }

      const learnMore = (
        <ExternalLink href="https://docs.sentry.io/product/alerts/uptime-monitoring/uptime-tracing/" />
      );

      // Check if there are only system spans (no real user spans)
      const hasOnlySystemSpans = spanCount !== undefined && spanCount === 0;
      const totalSpanCount =
        spanCount === undefined ? undefined : spanCount + SYSTEM_UPTIME_SPAN_COUNT;

      const badge =
        totalSpanCount === undefined ? (
          <Placeholder height="20px" width="60px" />
        ) : hasOnlySystemSpans ? (
          <Tooltip
            aria-label={t('Trace sampling')}
            title={
              traceSampling
                ? tct(
                    'Only Uptime Spans are present in this trace. Configure your SDKs to see correlated spans across services. [learnMore:Learn more].',
                    {learnMore}
                  )
                : tct(
                    'Span sampling is disabled. Enable sampling to collect trace data. [learnMore:Learn more].',
                    {learnMore}
                  )
            }
          >
            <Tag variant="muted">{t('%s spans', totalSpanCount)}</Tag>
          </Tooltip>
        ) : (
          <Tag variant="info">{t('%s spans', totalSpanCount)}</Tag>
        );

      return (
        <TraceCell>
          <Link to={getUptimeTraceLink({organization, timestamp, traceId})}>
            {getShortEventId(traceId)}
          </Link>
          {badge}
        </TraceCell>
      );
    }
    case 'regionName':
      return <Cell>{isMiss ? emptyCell : check.regionName}</Cell>;
    default:
      return <Cell>{check[column.key]}</Cell>;
  }
}

function getUptimeTraceLink({
  organization,
  timestamp,
  traceId,
  targetId,
}: {
  organization: Organization;
  timestamp: string;
  traceId: string;
  targetId?: string;
}) {
  return {
    pathname: `/organizations/${organization.slug}/performance/trace/${traceId}/`,
    query: {
      timestamp: new Date(timestamp).getTime() / 1000,
      ...(targetId ? {node: `uptime-check-${targetId}`} : {}),
    },
  };
}

const Cell = styled('div')`
  display: flex;
  align-items: center;
  text-align: left;
  gap: ${p => p.theme.space.md};
`;

const TimeCell = styled(Cell)`
  color: ${p => p.theme.tokens.content.secondary};
  text-decoration: underline;
  text-decoration-style: dotted;
`;

const TraceCell = styled(Cell)`
  gap: ${p => p.theme.space.xs};
`;

const StatusCell = styled(Cell)<{color: string}>`
  color: ${p => p.color};
`;
