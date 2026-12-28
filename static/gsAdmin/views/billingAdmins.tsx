import {Table} from '@sentry/scraps/table';

import {ResultGrid} from 'sentry/components/resultGrid';

import {PageHeader} from 'admin/components/pageHeader';

const getRow = (row: any) => [
  <Table.RowCell key="id">{row.id}</Table.RowCell>,
  <Table.RowCell key="email">{row.email}</Table.RowCell>,
  <Table.RowCell key="permission">{row.permission}</Table.RowCell>,
];

export function BillingAdmins() {
  return (
    <div>
      <PageHeader title="Billing Admin Users" />

      <ResultGrid
        inPanel
        path="/_admin/billingadmins"
        endpoint="/billingadmins/"
        columns={[
          {key: 'id', label: 'User Id'},
          {key: 'email', label: 'Email'},
          {key: 'permission', label: 'Permission'},
        ]}
        columnsForRow={getRow}
      />
    </div>
  );
}
