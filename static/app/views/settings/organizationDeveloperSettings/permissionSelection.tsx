import {Fragment} from 'react';

import {withFieldGroup} from '@sentry/scraps/form';

import {
  CONTINUOUS_INTEGRATION_SENTRY_APP_PERMISSION,
  SAVED_QUERY_SENTRY_APP_PERMISSION,
  SENTRY_APP_PERMISSIONS,
  SERVICE_ACCOUNT_SENTRY_APP_PERMISSION,
  USER_PREFERENCE_SENTRY_APP_PERMISSION,
  type PermissionObj,
} from 'sentry/constants';
import {t} from 'sentry/locale';
import type {Permissions, PermissionValue} from 'sentry/types/integrations';
import {toResourcePermissions} from 'sentry/utils/consolidatedScopes';

/**
 * Presents API scopes in a resource-centric way: one select per resource,
 * which rolls up into a flat list of scopes.
 *
 *
 * API Scope vs Permission
 *
 *    "API Scopes" are the string identifier that gates an endpoint. For example,
 *    `project:read` or `org:admin`. They're made up of two parts:
 *
 *       <resource>:<access>
 *
 *    "Permissions" are a more user-friendly way of conveying this same information.
 *    They're roughly the same with one exception:
 *
 *       - No Access
 *       - Read
 *       - Read & Write
 *       - Admin
 *
 *    "Read & Write" actually maps to the `write` access level since `read` is
 *    implied. Similarly, `admin` implies `read` and `write`.
 *
 *    The form stores Permissions per Resource, for example:
 *
 *       {
 *         'Project': 'admin',
 *         'Organization': 'write',
 *       }
 *
 *    `permissionStateToList` turns that into the full list of API Scopes,
 *    including implied scopes:
 *
 *       ['project:read', 'project:write', 'project:admin', 'org:read', 'org:write']
 *
 */

const PERMISSION_VALUES: PermissionValue[] = ['no-access', 'read', 'write', 'admin'];

const DEFAULT_PERMISSION_OPTIONS = [
  ...SENTRY_APP_PERMISSIONS,
  SAVED_QUERY_SENTRY_APP_PERMISSION,
  SERVICE_ACCOUNT_SENTRY_APP_PERMISSION,
  USER_PREFERENCE_SENTRY_APP_PERMISSION,
];

/**
 * Converts per-resource Permissions to a list of raw API scopes we can send
 * to the server. For example:
 *
 *    ['org:read', 'org:write', ...]
 *
 */
export function permissionStateToList(
  permissions: Permissions,
  hasContinuousIntegration: boolean,
  options: readonly PermissionObj[] = DEFAULT_PERMISSION_OPTIONS
) {
  const scopes = Object.entries(permissions).flatMap(
    ([resource, value]) =>
      options.find(option => option.resource === resource)?.choices[value]?.scopes ?? []
  );

  if (hasContinuousIntegration) {
    scopes.push(CONTINUOUS_INTEGRATION_SENTRY_APP_PERMISSION.scope);
  }

  return scopes;
}

const defaultProps: {
  appPublished?: boolean;
  /**
   * Permissions to display. Personal tokens show fewer than integrations.
   */
  displayedPermissions?: readonly PermissionObj[];
} = {};

export const PermissionSelection = withFieldGroup({
  defaultValues: {permissions: toResourcePermissions([])},
  props: defaultProps,
  render: ({
    group,
    appPublished = false,
    displayedPermissions = SENTRY_APP_PERMISSIONS,
  }) => (
    <Fragment>
      {displayedPermissions.map(config => (
        <group.AppField key={config.resource} name={`permissions.${config.resource}`}>
          {field => (
            <field.Layout.Row
              label={config.label ?? config.resource}
              hintText={config.help}
            >
              <field.Select
                value={field.state.value ?? null}
                onChange={field.handleChange}
                options={PERMISSION_VALUES.flatMap(value => {
                  const choice = config.choices[value];
                  return choice ? [{value, label: choice.label}] : [];
                })}
                disabled={
                  appPublished &&
                  t('Cannot update permissions on a published integration')
                }
              />
            </field.Layout.Row>
          )}
        </group.AppField>
      ))}
    </Fragment>
  ),
});
