import {Stack} from '@sentry/scraps/layout';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {t, tn} from 'sentry/locale';
import {
  getPermissionLevel,
  PERMISSIONS,
} from 'sentry/views/seerWorkflows/automations/serviceAccountAccess';

const COLUMNS: TableColumnConfig[] = [
  {key: 'resource', width: 'minmax(0, 1fr)'},
  {key: 'access', width: 'auto'},
];

export function PermissionCount({scopes}: {scopes: string[]}) {
  const selected = new Set(scopes);
  const count = PERMISSIONS.filter(
    permission => getPermissionLevel(permission, selected) !== 'no-access'
  ).length;
  return <Text>{tn('%s permission', '%s permissions', count)}</Text>;
}

/**
 * A read-only view of the resource levels the Seer automation form's
 * `ServiceAccountPermissions` picker sets.
 */
export function ServiceAccountPermissionTable({scopes}: {scopes: string[]}) {
  const selected = new Set(scopes);
  return (
    <Table
      columns={COLUMNS}
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('Resource')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Access')}</Table.HeaderCell>
        </Table.HeaderRow>
      }
    >
      {PERMISSIONS.map(permission => {
        const level = getPermissionLevel(permission, selected);
        return (
          <Table.Row key={permission.resource}>
            <Table.RowCell>
              <Stack gap="xs">
                <Text bold>{permission.label ?? permission.resource}</Text>
                <Text size="sm" variant="muted">
                  {permission.help}
                </Text>
              </Stack>
            </Table.RowCell>
            <Table.RowCell justify="end">
              <Text variant={level === 'no-access' ? 'muted' : 'primary'}>
                {Object.entries(permission.choices).find(
                  ([choiceLevel]) => choiceLevel === level
                )?.[1].label ?? t('No Access')}
              </Text>
            </Table.RowCell>
          </Table.Row>
        );
      })}
    </Table>
  );
}
