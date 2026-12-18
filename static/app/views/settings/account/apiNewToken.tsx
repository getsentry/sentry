import {Fragment, useCallback, useState} from 'react';
import {useNavigate} from 'react-router';
import {useMutation, useQueryClient} from '@tanstack/react-query';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {
  defaultFormOptions,
  DisplayField,
  useScrapsForm,
  useStore,
} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {Panel} from 'sentry/components/panels/panel';
import {PanelBody} from 'sentry/components/panels/panelBody';
import {PanelHeader} from 'sentry/components/panels/panelHeader';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {
  ATTACHMENT_SENTRY_APP_PERMISSION,
  DISTRIBUTION_SENTRY_APP_PERMISSION,
  SAVED_QUERY_SENTRY_APP_PERMISSION,
  SENTRY_APP_PERMISSIONS,
  SERVICE_ACCOUNT_SENTRY_APP_PERMISSION,
  USER_PREFERENCE_SENTRY_APP_PERMISSION,
  type PermissionObj,
} from 'sentry/constants';
import {t, tct} from 'sentry/locale';
import type {Permissions} from 'sentry/types/integrations';
import type {NewInternalAppApiToken} from 'sentry/types/user';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {handleXhrErrorResponse} from 'sentry/utils/handleXhrErrorResponse';
import {fetchMutation} from 'sentry/utils/queryClient';
import type {RequestError} from 'sentry/utils/requestError/requestError';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';
import {displayNewToken} from 'sentry/views/settings/components/newTokenHandler';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';
import {
  PermissionSelection,
  permissionStateToList,
} from 'sentry/views/settings/organizationDeveloperSettings/permissionSelection';

import {apiTokensOptions} from './apiTokensOptions';
import {
  GranularPermissionSelection,
  granularPermissionsToScopes,
  type GranularPermissions,
} from './granularPermissionSelection';
import {
  CUSTOM_PERMISSIONS,
  PermissionBundleIntro,
  PermissionBundleOptions,
} from './permissionBundleSelection';

const API_INDEX_ROUTE = '/settings/account/api/auth-tokens/';

const schema = z.object({
  name: z.string(),
  // A bundle scope, CUSTOM_PERMISSIONS, or empty until the user picks one.
  permissionSelection: z.string(),
});

const INITIAL_PERMISSIONS: Permissions = {
  Event: 'no-access',
  Team: 'no-access',
  Member: 'no-access',
  Project: 'no-access',
  Release: 'no-access',
  Organization: 'no-access',
  Alerts: 'no-access',
  Attachment: 'no-access',
  Distribution: 'no-access',
  Inbox: 'no-access',
  SavedQuery: 'no-access',
  ServiceAccount: 'no-access',
  UserPreference: 'no-access',
};

// Personal tokens can't be used for Distribution. The point of
// Distribution is to embed the token into an app. We don't want people
// using personal tokens for that.
const DISPLAYED_PERMISSIONS: PermissionObj[] = [
  ...SENTRY_APP_PERMISSIONS.filter(o => o !== DISTRIBUTION_SENTRY_APP_PERMISSION),
  ATTACHMENT_SENTRY_APP_PERMISSION,
  SAVED_QUERY_SENTRY_APP_PERMISSION,
  USER_PREFERENCE_SENTRY_APP_PERMISSION,
  SERVICE_ACCOUNT_SENTRY_APP_PERMISSION,
  {
    resource: 'Inbox',
    label: t('Personal Inbox'),
    help: t('Your inbox items and activity'),
    choices: {
      'no-access': {label: 'No Access', scopes: []},
      read: {label: 'Read', scopes: ['inbox:read']},
      write: {label: 'Read & Write', scopes: ['inbox:read', 'inbox:write']},
    },
  },
];

function getPermissionsPreview(scopes: string[]): string {
  return scopes.join(', ');
}

export default function ApiNewToken() {
  const [permissions, setPermissions] = useState({...INITIAL_PERMISSIONS});
  const [granularPermissions, setGranularPermissions] = useState<GranularPermissions>({});
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const organization = useOrganization({allowNull: true});

  // Personal tokens aren't tied to an organization, so the flag is read from
  // the organization currently in context.
  const hasGranularPermissions =
    organization?.features.includes('granular-permission-scopes-ui') ?? false;
  const hasPermissionBundles =
    organization?.features.includes('permission-bundles') ?? false;

  const handleGoBack = useCallback(
    () => navigate(normalizeUrl(API_INDEX_ROUTE)),
    [navigate]
  );

  const getScopes = (permissionSelection: string): string[] => {
    if (hasPermissionBundles && permissionSelection !== CUSTOM_PERMISSIONS) {
      return permissionSelection ? [permissionSelection] : [];
    }
    return Array.from(
      new Set<string>(
        hasGranularPermissions
          ? granularPermissionsToScopes(granularPermissions)
          : permissionStateToList(permissions, false, DISPLAYED_PERMISSIONS)
      )
    ).sort();
  };

  const mutation = useMutation({
    mutationFn: (data: {name: string; scopes: string[]}) =>
      fetchMutation<NewInternalAppApiToken>({
        url: getApiUrl('/api-tokens/'),
        method: 'POST',
        data,
      }),
    onSuccess: token => {
      toast.success(t('Created personal token.'));
      queryClient.invalidateQueries({queryKey: apiTokensOptions.queryKey});
      displayNewToken(token.token, handleGoBack);
    },
    onError: (error: RequestError) => {
      const message = t('Failed to create a new personal token.');
      handleXhrErrorResponse(message, error);
      toast.error(message);
    },
  });

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {name: '', permissionSelection: ''},
    validators: {onDynamic: schema},
    onSubmit: ({value}) => {
      toast.loading(t('Saving changes...'));
      return mutation
        .mutateAsync({name: value.name, scopes: getScopes(value.permissionSelection)})
        .catch(() => {});
    },
  });

  const permissionSelection = useStore(
    form.store,
    state => state.values.permissionSelection
  );
  const usesCustomPermissions =
    !hasPermissionBundles || permissionSelection === CUSTOM_PERMISSIONS;
  const scopes = getScopes(permissionSelection);
  const permissionsPreview = getPermissionsPreview(scopes);

  return (
    <SentryDocumentTitle title={t('Create New Personal Token')}>
      <div>
        <SettingsPageHeader
          title={t('Create New Personal Token')}
          subtitle={
            <Stack gap="md">
              <div>
                {t(
                  "Personal tokens allow you to perform actions against the Sentry API on behalf of your account. They're the easiest way to get started using the API."
                )}
              </div>
              <div>
                {tct(
                  'For more information on how to use the web API, see our [link:documentation].',
                  {link: <ExternalLink href="https://docs.sentry.io/api/" />}
                )}
              </div>
            </Stack>
          }
        />
        <form.AppForm form={form}>
          <form.FieldGroup title={t('General')}>
            <form.AppField name="name">
              {field => (
                <field.Layout.Row
                  label={t('Name')}
                  hintText={t('A name to help you identify this token.')}
                >
                  <field.Input value={field.state.value} onChange={field.handleChange} />
                </field.Layout.Row>
              )}
            </form.AppField>
          </form.FieldGroup>
          <Panel>
            <PanelHeader>{t('Permissions')}</PanelHeader>
            <PanelBody>
              {hasPermissionBundles && (
                <Fragment>
                  <PermissionBundleIntro />
                  <form.AppField name="permissionSelection">
                    {field => (
                      <field.RadioGroup
                        value={field.state.value}
                        onChange={field.handleChange}
                      >
                        {({Item}) => (
                          <Flex flexGrow={1} padding="xl" borderBottomColor="secondary">
                            <field.Layout.Stack label={t('Bundle or Custom Permissions')}>
                              <PermissionBundleOptions Item={Item} />
                            </field.Layout.Stack>
                          </Flex>
                        )}
                      </field.RadioGroup>
                    )}
                  </form.AppField>
                </Fragment>
              )}
              {usesCustomPermissions &&
                (hasGranularPermissions ? (
                  <GranularPermissionSelection
                    permissions={granularPermissions}
                    onChange={setGranularPermissions}
                  />
                ) : (
                  <PermissionSelection
                    appPublished={false}
                    displaySpecialPermissions={false}
                    permissions={permissions}
                    onChange={nextPermissions => {
                      setPermissions({...nextPermissions});
                    }}
                    displayedPermissions={DISPLAYED_PERMISSIONS}
                  />
                ))}
              <DisplayField.Row
                label={t('Permissions Preview')}
                hintText={t('Your token will have the following scopes.')}
                padding="xl"
              >
                <Text>{permissionsPreview || '—'}</Text>
              </DisplayField.Row>
            </PanelBody>
          </Panel>
          <Flex justify="end" gap="md" padding="md">
            <Button onClick={handleGoBack}>{t('Cancel')}</Button>
            <form.SubmitButton disabled={mutation.isSuccess || scopes.length === 0}>
              {t('Create Token')}
            </form.SubmitButton>
          </Flex>
        </form.AppForm>
      </div>
    </SentryDocumentTitle>
  );
}
