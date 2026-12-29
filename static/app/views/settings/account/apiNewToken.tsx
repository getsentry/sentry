import {Fragment, useCallback, useEffect, useState} from 'react';
import {useLocation, useNavigate} from 'react-router';
import {useMutation, useQueryClient} from '@tanstack/react-query';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, DisplayField, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {LoadingError} from 'sentry/components/loadingError';
import {Panel} from 'sentry/components/panels/panel';
import {PanelBody} from 'sentry/components/panels/panelBody';
import {PanelHeader} from 'sentry/components/panels/panelHeader';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {OrganizationPicker} from 'sentry/components/tokenOrganizations/organizationPicker';
import {SignInAgainAlert} from 'sentry/components/tokenOrganizations/signInAgainAlert';
import {
  isRecentSignInRequired,
  isSudoCanceled,
} from 'sentry/components/tokenOrganizations/signInErrors';
import {useOrganizationSelection} from 'sentry/components/tokenOrganizations/useOrganizationSelection';
import {useSignInAgain} from 'sentry/components/tokenOrganizations/useSignInAgain';
import {
  useHasTokenOrganizations,
  useTokenOrganizationOptions,
} from 'sentry/components/tokenOrganizations/useTokenOrganizationOptions';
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
import {
  readStorageValue,
  removeStorageValue,
  writeStorageValue,
} from 'sentry/utils/useSessionStorage';
import {useUser} from 'sentry/utils/useUser';
import {displayNewToken} from 'sentry/views/settings/components/newTokenHandler';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';
import {
  PermissionSelection,
  permissionStateToList,
} from 'sentry/views/settings/organizationDeveloperSettings/permissionSelection';

import {apiTokensOptions} from './apiTokensOptions';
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
  permissions: z.custom<Permissions>(),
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

type FormValues = z.infer<typeof schema>;

type Features = {hasPermissionBundles: boolean};

function usesCustomPermissions(
  permissionSelection: string,
  {hasPermissionBundles}: Features
): boolean {
  return !hasPermissionBundles || permissionSelection === CUSTOM_PERMISSIONS;
}

function getScopes(values: FormValues, features: Features): string[] {
  if (!usesCustomPermissions(values.permissionSelection, features)) {
    return values.permissionSelection ? [values.permissionSelection] : [];
  }
  return Array.from(
    new Set<string>(
      permissionStateToList(values.permissions, false, DISPLAYED_PERMISSIONS)
    )
  ).sort();
}

const DRAFT_KEY = 'new-personal-token';

type Draft = {userId: string; values: FormValues};

export default function ApiNewToken() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const organization = useOrganization({allowNull: true});

  // Personal tokens aren't tied to an organization, so the flag is read from
  // the organization currently in context.
  const features: Features = {
    hasPermissionBundles: organization?.features.includes('permission-bundles') ?? false,
  };

  const user = useUser();
  const {pathname, search} = useLocation();
  const organizations = useTokenOrganizationOptions({
    isEnabled: useHasTokenOrganizations(),
  });
  const selection = useOrganizationSelection({
    options: organizations.options ?? [],
    savedIds: null,
    storageKey: DRAFT_KEY,
    userId: user.id,
  });
  const signInAgain = useSignInAgain();

  // Keeps the form while the user leaves to sign in. It's only for the return, not for later
  // visits.
  const [draft] = useState(() => readStorageValue<Draft | null>(DRAFT_KEY, null));
  useEffect(() => removeStorageValue(DRAFT_KEY), []);
  const saveDraft = () =>
    writeStorageValue(DRAFT_KEY, {userId: user.id, values: form.state.values});

  const handleGoBack = useCallback(
    () => navigate(normalizeUrl(API_INDEX_ROUTE)),
    [navigate]
  );

  const mutation = useMutation({
    mutationFn: (data: {name: string; scopes: string[]; organizationIds?: string[]}) =>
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
      if (isSudoCanceled(error) || isRecentSignInRequired(error)) {
        toast.dismiss();
        return;
      }
      const detail = error.responseJSON?.detail;
      if (error.status === 429 && typeof detail === 'string') {
        toast.error(detail);
        return;
      }
      const message = t('Failed to create a new personal token.');
      handleXhrErrorResponse(message, error);
      toast.error(message);
    },
  });

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues:
      draft?.userId === user.id
        ? draft.values
        : {name: '', permissionSelection: '', permissions: {...INITIAL_PERMISSIONS}},
    validators: {onDynamic: schema},
    onSubmit: ({value}) => {
      toast.loading(t('Saving changes...'));
      return mutation
        .mutateAsync({
          name: value.name,
          scopes: getScopes(value, features),
          organizationIds: organizations.options ? selection.selectedIds : undefined,
        })
        .catch(() => {});
    },
  });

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
          {organizations.isError && <LoadingError onRetry={organizations.refetch} />}
          {organizations.options && (
            <Panel>
              <PanelHeader>{t('Organizations')}</PanelHeader>
              <PanelBody>
                <Stack gap="md" padding="xl">
                  <Text variant="muted">
                    {t('Choose the organizations this token can access.')}
                  </Text>
                  <OrganizationPicker
                    selection={selection}
                    returnTo={`${pathname}${search}`}
                    disabled={mutation.isPending || mutation.isSuccess}
                    onLeave={saveDraft}
                  />
                </Stack>
              </PanelBody>
            </Panel>
          )}
          <Panel>
            <PanelHeader>{t('Permissions')}</PanelHeader>
            <PanelBody>
              {features.hasPermissionBundles && (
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
              <form.Subscribe
                selector={state =>
                  usesCustomPermissions(state.values.permissionSelection, features)
                }
              >
                {showCustomPermissions =>
                  showCustomPermissions && (
                    <form.AppField name="permissions">
                      {field => (
                        <field.Base>
                          {() => (
                            // BaseField lays out its children in a row, and
                            // PermissionSelection renders one row per permission.
                            <Stack flexGrow={1}>
                              <PermissionSelection
                                appPublished={false}
                                displaySpecialPermissions={false}
                                permissions={field.state.value}
                                onChange={nextPermissions =>
                                  field.handleChange({...nextPermissions})
                                }
                                displayedPermissions={DISPLAYED_PERMISSIONS}
                              />
                            </Stack>
                          )}
                        </field.Base>
                      )}
                    </form.AppField>
                  )
                }
              </form.Subscribe>
              <DisplayField.Row
                label={t('Permissions Preview')}
                hintText={t('Your token will have the following scopes.')}
                padding="xl"
              >
                <form.Subscribe
                  selector={state =>
                    getPermissionsPreview(getScopes(state.values, features))
                  }
                >
                  {permissionsPreview => <Text>{permissionsPreview || '—'}</Text>}
                </form.Subscribe>
              </DisplayField.Row>
            </PanelBody>
          </Panel>
          {isRecentSignInRequired(mutation.error) && (
            <SignInAgainAlert
              busy={signInAgain.isPending}
              onSignIn={() => {
                selection.saveDraft();
                saveDraft();
                signInAgain.mutate();
              }}
            />
          )}
          <Flex justify="end" gap="md" padding="md">
            <Button onClick={handleGoBack}>{t('Cancel')}</Button>
            <form.Subscribe
              selector={state => getScopes(state.values, features).length === 0}
            >
              {hasNoScopes => (
                <form.SubmitButton
                  disabled={
                    mutation.isSuccess ||
                    hasNoScopes ||
                    organizations.isPending ||
                    organizations.isError
                  }
                >
                  {t('Create Token')}
                </form.SubmitButton>
              )}
            </form.Subscribe>
          </Flex>
        </form.AppForm>
      </div>
    </SentryDocumentTitle>
  );
}
