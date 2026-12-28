import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {TableNoDataPanel} from 'sentry/components/tables/tableNoDataPanel';
import {t} from 'sentry/locale';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';

import {
  classifierRateField,
  SESSIONS_COUNT,
  USERS_COUNT,
  useSessionClassifiers,
  useSessionsAggregates,
} from './api';
import {CRASH_FREE_RATE, HEALTHY_RATE, HEALTHY_USER_RATE} from './sessionsChart';

const AGGREGATE_FIELDS = [
  SESSIONS_COUNT,
  USERS_COUNT,
  HEALTHY_RATE,
  HEALTHY_USER_RATE,
  CRASH_FREE_RATE,
];

interface SessionsAggregatesTableProps {
  query: string;
  /**
   * Attributes to split the sessions by, one row per combination of their values.
   */
  groupBy?: string[];
}

/**
 * Sessions, users and their health rates, one row per combination of the
 * `groupBy` values, or a single total row without one.
 */
export function SessionsAggregatesTable({
  query,
  groupBy = [],
}: SessionsAggregatesTableProps) {
  // A rate per classifier: of the sessions it looked at, the share it matched.
  const {classifiers} = useSessionClassifiers();
  const classifierFields = classifiers.map(classifier =>
    classifierRateField(classifier.attribute)
  );
  const fields = [...groupBy, ...AGGREGATE_FIELDS, ...classifierFields];
  const {data, isPending, error} = useSessionsAggregates({
    fields,
    query,
    sort: `-${SESSIONS_COUNT}`,
  });

  if (isPending) {
    return <LoadingIndicator />;
  }
  if (error) {
    return <Text variant="danger">{t('Could not load the aggregates.')}</Text>;
  }

  const rows = data?.data ?? [];
  const columns = fields.map(field => ({
    key: field,
    width: groupBy.includes(field) ? 'minmax(180px, 2fr)' : 'minmax(110px, 1fr)',
  }));

  return (
    <Table columns={columns} scrollable data-test-id="sessions-aggregates-table">
      <Table.HeaderRow>
        {groupBy.map(key => (
          <Table.HeaderCell key={key}>{key}</Table.HeaderCell>
        ))}
        <Table.HeaderCell>{t('Sessions')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Users')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Healthy sessions')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Healthy users')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Crash-free sessions')}</Table.HeaderCell>
        {classifiers.map(classifier => (
          <Table.HeaderCell key={classifier.attribute}>
            {classifier.name}
          </Table.HeaderCell>
        ))}
      </Table.HeaderRow>
      {rows.length === 0 ? (
        <TableNoDataPanel />
      ) : (
        rows.map((row, index) => (
          <Table.Row key={index}>
            {groupBy.map(key => (
              <Table.RowCell key={key}>
                <Text ellipsis>{formatGroupValue(row[key])}</Text>
              </Table.RowCell>
            ))}
            <Table.RowCell>{formatCount(row[SESSIONS_COUNT])}</Table.RowCell>
            <Table.RowCell>{formatCount(row[USERS_COUNT])}</Table.RowCell>
            <Table.RowCell>{formatRate(row[HEALTHY_RATE])}</Table.RowCell>
            <Table.RowCell>{formatRate(row[HEALTHY_USER_RATE])}</Table.RowCell>
            <Table.RowCell>{formatRate(row[CRASH_FREE_RATE])}</Table.RowCell>
            {classifierFields.map(field => (
              <Table.RowCell key={field}>{formatRate(row[field])}</Table.RowCell>
            ))}
          </Table.Row>
        ))
      )}
    </Table>
  );
}

function formatGroupValue(value: string | number | null | undefined) {
  return value === null || value === undefined || value === '' ? t('(none)') : value;
}

function formatCount(value: string | number | null | undefined) {
  return typeof value === 'number' ? value.toLocaleString() : '—';
}

function formatRate(value: string | number | null | undefined) {
  return typeof value === 'number' ? formatPercentage(value) : '—';
}
