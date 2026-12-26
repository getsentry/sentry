import {useQuery} from '@tanstack/react-query';

import {DateTime} from '@sentry/scraps/dateTime';
import {Stack} from '@sentry/scraps/layout';
import {Table} from '@sentry/scraps/table';
import {Heading, Text} from '@sentry/scraps/text';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {apiOptions} from 'sentry/utils/api/apiOptions';

import {displayPriceWithCents} from 'getsentry/utils/billing';

type LedgerEntry = {
  amountCents: number;
  countsTowardBalance: boolean;
  dateAdded: string;
  description: string | null;
  id: number;
  invoiceId: number;
  type: 'deposit' | 'withdrawal';
};

type LedgerLineItem = {
  balanceCents: number;
  entries: LedgerEntry[];
  name: string;
  uid: string;
};

const COLUMNS = [
  {key: 'date', width: '200px'},
  {key: 'type', width: '160px'},
  {key: 'amount', width: '120px'},
  {key: 'description', width: '1fr'},
  {key: 'invoice', width: '120px'},
];

function entryType(entry: LedgerEntry): string {
  if (entry.type === 'withdrawal') {
    return 'Withdrawal';
  }
  // A deposit counts toward the balance only once its invoice is paid.
  return entry.countsTowardBalance ? 'Deposit' : 'Deposit (unpaid)';
}

export function CustomerCreditLedger({orgId}: {orgId: string}) {
  const {data, isPending, isError, refetch} = useQuery(
    apiOptions.as<{lineItems: LedgerLineItem[]}>()(
      '/_admin/customers/$organizationIdOrSlug/ledger-grants/',
      {path: {organizationIdOrSlug: orgId}, staleTime: 0}
    )
  );

  if (isPending) {
    return <LoadingIndicator />;
  }
  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }
  if (data.lineItems.length === 0) {
    return (
      <Stack padding="lg">
        <Text variant="muted">This contract has no credit-only line items.</Text>
      </Stack>
    );
  }

  return (
    <Stack gap="xl" padding="lg">
      {data.lineItems.map(lineItem => (
        <Stack key={lineItem.uid} gap="md">
          <Heading as="h4">
            {`${lineItem.name} balance: ${displayPriceWithCents({cents: lineItem.balanceCents})}`}
          </Heading>
          <Table
            columns={COLUMNS}
            header={
              <Table.HeaderRow>
                <Table.HeaderCell>Time</Table.HeaderCell>
                <Table.HeaderCell>Type</Table.HeaderCell>
                <Table.HeaderCell align="right">Amount</Table.HeaderCell>
                <Table.HeaderCell>Description</Table.HeaderCell>
                <Table.HeaderCell>Invoice</Table.HeaderCell>
              </Table.HeaderRow>
            }
          >
            {lineItem.entries.length === 0 ? (
              <Table.Empty>No ledger entries</Table.Empty>
            ) : (
              lineItem.entries.map(entry => (
                <Table.Row key={entry.id}>
                  <Table.RowCell>
                    <DateTime date={entry.dateAdded} />
                  </Table.RowCell>
                  <Table.RowCell>{entryType(entry)}</Table.RowCell>
                  <Table.RowCell justify="end">
                    {displayPriceWithCents({cents: entry.amountCents})}
                  </Table.RowCell>
                  <Table.RowCell>{entry.description ?? '—'}</Table.RowCell>
                  <Table.RowCell>{entry.invoiceId}</Table.RowCell>
                </Table.Row>
              ))
            )}
          </Table>
        </Stack>
      ))}
    </Stack>
  );
}
