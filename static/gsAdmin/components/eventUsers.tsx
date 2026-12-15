import {Fragment} from 'react';

import {Button} from '@sentry/scraps/button';
import {Table} from '@sentry/scraps/table';

import {ResultGrid} from 'sentry/components/resultGrid';

import {openAdminConfirmModal} from 'admin/components/adminConfirmationModal';

type Props = {onRemoveEmail: (hash: string) => void; orgId: string; projectId: string};

export function EventUsers({orgId, projectId, onRemoveEmail}: Props) {
  const getRow = (row: any) => {
    if (row.identifier === null) {
      return [];
    }

    return [
      <Table.RowCell key="email">{row.email}</Table.RowCell>,
      <Table.RowCell key="id" justify="center">
        {row.identifier}
      </Table.RowCell>,
      <Table.RowCell key="hash" justify="center">
        {row.hash}
      </Table.RowCell>,
      <Table.RowCell key="actions" justify="center">
        <Button
          size="xs"
          variant="danger"
          onClick={() =>
            openAdminConfirmModal({
              header: <h4>Remove Event User</h4>,
              modalSpecificContent: (
                <Fragment>
                  <p>
                    <strong>
                      You're removing this user from events of the{' '}
                      <code>{projectId}</code> project:
                    </strong>
                  </p>
                  <p>
                    <strong>Email:</strong> {row.email}
                    <br />
                    <strong>ID:</strong> {row.identifier}
                    <br />
                    <strong>User Hash:</strong> {row.hash}
                  </p>
                </Fragment>
              ),
              onConfirm: () => onRemoveEmail(row.hash),
            })
          }
        >
          Delete Email
        </Button>
      </Table.RowCell>,
    ];
  };

  return (
    <ResultGrid
      inPanel
      path={`/_admin/customers/${orgId}/projects/${projectId}/`}
      endpoint={`/projects/${orgId}/${projectId}/users/`}
      hasSearch
      defaultParams={{per_page: 10}}
      columns={[
        {key: 'email', label: 'Email'},
        {key: 'id', label: 'ID', width: 150, align: 'center'},
        {key: 'hash', label: 'User Hash', width: 150, align: 'center'},
        {key: 'actions', label: 'Delete Email', width: 150, align: 'center'},
      ]}
      columnsForRow={getRow}
    />
  );
}
