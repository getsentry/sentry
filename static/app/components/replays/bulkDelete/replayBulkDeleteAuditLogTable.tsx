import styled from '@emotion/styled';

import {Alert} from '@sentry/scraps/alert';
import {DateTime} from '@sentry/scraps/dateTime';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';

import {t} from 'sentry/locale';
import {RequestError, ERROR_MAP} from 'sentry/utils/requestError/requestError';

import type {ReplayBulkDeleteAuditLog} from './types';

const AUDIT_LOG_COLUMNS: TableColumnConfig[] = [
  {key: 'id', width: 'max-content'},
  {key: 'dateCreated', width: 'max-content'},
  {key: 'query', width: '1fr'},
  {key: 'countDeleted', width: 'max-content'},
  {key: 'status', width: 'max-content'},
];

export function ReplayBulkDeleteAuditLogTable({
  error,
  isPending,
  rows,
}: {
  error: Error | null;
  isPending: boolean;
  rows: ReplayBulkDeleteAuditLog[] | undefined;
}) {
  return (
    <Table
      columns={AUDIT_LOG_COLUMNS}
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('ID')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Date Created')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Query')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Count Deleted')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Status')}</Table.HeaderCell>
        </Table.HeaderRow>
      }
    >
      {isPending ? (
        <Table.Loading />
      ) : error ? (
        <Table.Empty>
          <Alert variant="danger">
            {t('Sorry, the list could not be loaded. ')}
            {getErrorMessage(error)}
          </Alert>
        </Table.Empty>
      ) : rows?.length ? (
        rows.map(row => (
          <Table.Row key={row.id}>
            <Table.RowCell>{row.id}</Table.RowCell>
            <Table.RowCell>
              <DateTime date={row.dateCreated} />
            </Table.RowCell>
            <Table.RowCell>
              <Query>
                <dt>{t('Query')}</dt>
                <dd>
                  <code>{row.query}</code>
                </dd>
                <dt>{t('Date Range')}</dt>
                <dd>
                  <code>{row.rangeStart}</code>
                  <br />
                  <code>{row.rangeEnd}</code>
                </dd>
                <dt>{t('Environments')}</dt>
                <dd>
                  <code>{row.environments.join(', ')}</code>
                </dd>
              </Query>
            </Table.RowCell>
            <Table.RowCell>{row.countDeleted}</Table.RowCell>
            <Table.RowCell>{row.status}</Table.RowCell>
          </Table.Row>
        ))
      ) : (
        <Table.Empty>{t('No deletes found')}</Table.Empty>
      )}
    </Table>
  );
}

function getErrorMessage(fetchError: Error | string) {
  if (typeof fetchError === 'string') {
    return fetchError;
  }
  if (fetchError instanceof RequestError) {
    if (typeof fetchError?.responseJSON?.detail === 'string') {
      return fetchError.responseJSON.detail;
    }
    if (fetchError?.responseJSON?.detail?.message) {
      return fetchError.responseJSON.detail.message;
    }
    if (fetchError.name === ERROR_MAP[500]) {
      return t('There was an internal systems error.');
    }
  }
  return t(
    'This could be due to invalid search parameters or an internal systems error.'
  );
}

const Query = styled('dl')`
  max-width: 100%;
  overflow: scroll;
  padding-bottom: ${p => p.theme.space.md};
`;
