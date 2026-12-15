import {Tag} from '@sentry/scraps/badge';
import {DateTime} from '@sentry/scraps/dateTime';
import {ExternalLink, Link} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {ResultGrid} from 'sentry/components/resultGrid';

type Props = Partial<React.ComponentProps<typeof ResultGrid>> & {
  orgId: string;
  region: string;
};

const getRow = (region: string, row: any) => [
  <Table.RowCell key="name">
    {row.invoiceID ? (
      <Link to={`/_admin/invoices/${region}/${row.invoiceID}/`}>
        <DateTime date={row.dateCreated} />
      </Link>
    ) : (
      <DateTime date={row.dateCreated} />
    )}
  </Table.RowCell>,
  <Table.RowCell key="stripeId" justify="center">
    {row.stripeID ? (
      <ExternalLink href={`https://dashboard.stripe.com/charges/${row.stripeID}`}>
        {row.stripeID}
      </ExternalLink>
    ) : (
      'n/a'
    )}
  </Table.RowCell>,
  <Table.RowCell key="status" justify="center">
    <Tag variant={row.isPaid ? 'success' : 'warning'}>
      {row.isPaid ? 'paid' : row.failureCode}
    </Tag>
  </Table.RowCell>,
  <Table.RowCell key="card" justify="center">
    {row.cardLast4 ? `··· ${row.cardLast4}` : 'n/a'}
  </Table.RowCell>,
  <Table.RowCell key="amount" direction="column" align="end" gap="xs">
    ${(row.amount / 100).toLocaleString()}
    {row.isRefunded && (
      <Text size="xs">(${(row.amountRefunded / 100).toLocaleString()} refunded)</Text>
    )}
  </Table.RowCell>,
];

export function CustomerCharges({orgId, region, ...props}: Props) {
  return (
    <ResultGrid
      path={`/_admin/customers/${orgId}/`}
      endpoint={`/customers/${orgId}/charges/`}
      method="GET"
      defaultParams={{per_page: 10}}
      useQueryString={false}
      columns={[
        {key: 'name', label: 'Charge'},
        {key: 'stripeId', label: 'Stripe ID', width: 150, align: 'center'},
        {key: 'status', label: 'Status', width: 150, align: 'center'},
        {key: 'card', label: 'Card', width: 100, align: 'center'},
        {key: 'amount', label: 'Amount', width: 150, align: 'right'},
      ]}
      columnsForRow={row => getRow(region, row)}
      {...props}
    />
  );
}
