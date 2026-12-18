import {IconEdit} from '@sentry/icons/edit';
import {IconSync} from '@sentry/icons/sync';
import {useMutation} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {openConfirmModal} from '@sentry/scraps/confirm';
import {Link} from '@sentry/scraps/link';
import {useModal} from '@sentry/scraps/modal';
import {Table} from '@sentry/scraps/table';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {UserBadge} from 'sentry/components/idBadge/userBadge';
import {ResultGrid, type ResultGridColumn} from 'sentry/components/resultGrid';
import {Truncate} from 'sentry/components/truncate';
import {ConfigStore} from 'sentry/stores/configStore';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';

import {PageHeader} from 'admin/components/pageHeader';
import {UserPermissionsModal} from 'admin/components/users/userPermissionsModal';

// The snty-* SCIM teams live in the superuser organization; the endpoint rejects any other.
const SUPERUSER_ORG_SLUG = 'sentry';

export function SentryEmployees() {
  const {openModal} = useModal();
  const isUsersAdmin = ConfigStore.get('user').permissions.has('users.admin');

  const fullSyncMutation = useMutation({
    mutationFn: () =>
      fetchMutation({
        url: getApiUrl(
          '/_admin/customers/$organizationIdOrSlug/employees/sync-privileges/',
          {path: {organizationIdOrSlug: SUPERUSER_ORG_SLUG}}
        ),
        method: 'POST',
      }),
    onSuccess: () => {
      toast.success(
        'Started a full privilege sync. Refresh the page in a few minutes to see the result.'
      );
    },
    onError: () => {
      toast.error('Could not start the full privilege sync. Try again.');
    },
  });

  const confirmFullSync = () =>
    openConfirmModal({
      header: <Heading as="h2">Full Privilege Sync</Heading>,
      message: (
        <Text as="p">
          Every member of the {SUPERUSER_ORG_SLUG} organization gets exactly the staff,
          superuser, and admin permissions that their snty-* teams grant. Any of these
          granted by hand without a matching team are removed, including your own.
        </Text>
      ),
      confirmText: 'Run Full Sync',
      priority: 'danger',
      onConfirm: () => fullSyncMutation.mutate(),
    });

  const gridColumns: ResultGridColumn[] = [
    {key: 'user', label: 'User'},
    {key: 'email', label: 'Email', width: 100, align: 'center'},
    {key: 'isActive', label: 'Active', width: 100, align: 'center'},
    {key: 'isStaff', label: 'Staff', width: 100, align: 'center'},
    {key: 'isSuperuserRead', label: 'Superuser Read', width: 100, align: 'center'},
    {key: 'isSuperuserWrite', label: 'Superuser Write', width: 100, align: 'center'},
    {key: 'permissions', label: 'Permissions', width: 200, align: 'center'},
  ];
  if (isUsersAdmin) {
    gridColumns.push({
      key: 'assignPermissions',
      label: 'Edit Permissions',
      width: 100,
      align: 'center',
    });
  }

  const getRow = (row: any) => {
    const userRow = [
      <Table.RowCell key="user" overflow="visible">
        <Link to={`/_admin/users/${row.id}/`}>
          <UserBadge
            hideEmail
            user={row}
            displayName={<Truncate maxLength={40} value={row.name} />}
          />
        </Link>
      </Table.RowCell>,
      <Table.RowCell key="email" justify="center">
        {row.email}
      </Table.RowCell>,
      <Table.RowCell key="isActive" justify="center">
        {row.isActive ? 'True' : 'False'}
      </Table.RowCell>,
      <Table.RowCell key="isStaff" justify="center">
        {row.isStaff ? 'True' : 'False'}
      </Table.RowCell>,
      <Table.RowCell key="isSuperuserRead" justify="center">
        {row.isSuperuser ? 'True' : 'False'}
      </Table.RowCell>,
      <Table.RowCell key="isSuperuserWrite" justify="center">
        {row.permissions.includes('superuser.write') ? 'True' : 'False'}
      </Table.RowCell>,
      <Table.RowCell key="permissions" justify="center">
        <Text align="center">
          {row.permissions.map((perm: any, i: any) => {
            if (row.permissions.length > 1 && i < row.permissions.length - 1) {
              return perm + ', ';
            }
            return perm;
          })}
        </Text>
      </Table.RowCell>,
    ];
    if (isUsersAdmin) {
      userRow.push(
        <Table.RowCell key="assignPermissions" justify="center">
          <Button
            aria-label="Edit Permissions"
            onClick={() => {
              openModal(deps => (
                <UserPermissionsModal
                  {...deps}
                  user={row}
                  onSubmit={() => {
                    // TODO: ideally this would update the user instead of refresh the page
                    window.location.reload();
                  }}
                />
              ));
            }}
            size="sm"
            icon={<IconEdit size="xs" />}
          />
        </Table.RowCell>
      );
    }
    return userRow;
  };

  return (
    <div>
      <PageHeader title="Sentry Employees">
        {isUsersAdmin && (
          <Button
            size="sm"
            icon={<IconSync size="xs" />}
            disabled={fullSyncMutation.isPending}
            onClick={confirmFullSync}
          >
            Full Privilege Sync
          </Button>
        )}
      </PageHeader>
      <ResultGrid
        inPanel
        path="/_admin/employees/"
        endpoint="/employees/"
        columns={gridColumns}
        columnsForRow={getRow}
        hasSearch
        filters={{
          active: {
            name: 'Active',
            options: [
              ['true', 'True'],
              ['false', 'False'],
            ],
          },
          isEmployee: {
            name: 'Employee',
            options: [
              ['true', 'True'],
              ['false', 'False'],
            ],
          },
          staff: {
            name: 'Staff',
            options: [
              ['true', 'True'],
              ['false', 'False'],
            ],
          },
          superuserRead: {
            name: 'Superuser Read',
            options: [
              ['true', 'True'],
              ['false', 'False'],
            ],
          },
          superuserWrite: {
            name: 'Superuser Write',
            options: [
              ['true', 'True'],
              ['false', 'False'],
            ],
          },
          billingAdmin: {
            name: 'billing.admin',
            options: [
              ['true', 'True'],
              ['false', 'False'],
            ],
          },
          billingProvision: {
            name: 'billing.provision',
            options: [
              ['true', 'True'],
              ['false', 'False'],
            ],
          },
          broadcastsAdmin: {
            name: 'broadcasts.admin',
            options: [
              ['true', 'True'],
              ['false', 'False'],
            ],
          },
          relocationAdmin: {
            name: 'relocation.admin',
            options: [
              ['true', 'True'],
              ['false', 'False'],
            ],
          },
          usersAdmin: {
            name: 'users.admin',
            options: [
              ['true', 'True'],
              ['false', 'False'],
            ],
          },
          optionsAdmin: {
            name: 'options.admin',
            options: [
              ['true', 'True'],
              ['false', 'False'],
            ],
          },
        }}
        sortOptions={[['name', 'Name']]}
        defaultSort="user"
      />
    </div>
  );
}
