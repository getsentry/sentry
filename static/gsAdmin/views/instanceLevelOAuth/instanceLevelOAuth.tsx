import {Button} from '@sentry/scraps/button';
import {DateTime} from '@sentry/scraps/dateTime';
import {Link} from '@sentry/scraps/link';
import {useModal} from '@sentry/scraps/modal/store';
import {Table} from '@sentry/scraps/table';

import {ResultGrid} from 'sentry/components/resultGrid';

import {PageHeader} from 'admin/components/pageHeader';
import {NewInstanceLevelOAuthClient} from 'admin/views/instanceLevelOAuth/components/newInstanceLevelOAuthClient';

const getRow = (row: any) => [
  <Table.RowCell key="name">
    <strong>
      <Link to={`/_admin/instance-level-oauth/${row.clientID}/`}>{row.name}</Link>
    </strong>
  </Table.RowCell>,
  <Table.RowCell key="id" justify="center">
    {row.clientID}
  </Table.RowCell>,
  <Table.RowCell key="created" justify="end">
    <DateTime date={row.dateAdded} mode="date" year="always" />
  </Table.RowCell>,
];

export function InstanceLevelOAuth() {
  const {openModal} = useModal();

  return (
    <div>
      <PageHeader title="Instance Level OAuth Clients">
        <Button
          onClick={() => openModal(deps => <NewInstanceLevelOAuthClient {...deps} />)}
        >
          New Instance Level OAuth Client
        </Button>
      </PageHeader>
      <ResultGrid
        inPanel
        path="/_admin/instance-level-oauth/"
        endpoint="/_admin/instance-level-oauth/"
        columns={[
          {key: 'name', label: 'Name'},
          {key: 'id', label: 'Client ID', width: 500, align: 'center'},
          {key: 'created', label: 'Created', width: 250, align: 'right'},
        ]}
        columnsForRow={getRow}
        defaultSort="created"
      />
    </div>
  );
}
