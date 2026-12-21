import {useId} from 'react';
import {IconBot} from '@sentry/icons/bot';

import {Alert} from '@sentry/scraps/alert';
import {Avatar} from '@sentry/scraps/avatar';
import {Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Select} from '@sentry/scraps/select';
import {Text} from '@sentry/scraps/text';
import {ToggleCard} from '@sentry/scraps/toggleCard';

import {t, tct} from 'sentry/locale';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {
  getNewServiceAccountUrl,
  getServiceAccountsUrl,
} from 'sentry/views/settings/organizationServiceAccounts/paths';

import type {useOAuthServiceAccount} from './useOAuthServiceAccount';

type ServiceAccountState = ReturnType<typeof useOAuthServiceAccount>;

interface AuthorizeAsCardProps {
  disabled: boolean;
  /** The application's Organization card already picks the organization for both choices. */
  organizationScoped: boolean;
  serviceAccount: ServiceAccountState;
}

function getAuthErrorDetail(error: Error) {
  const detail = error instanceof RequestError ? error.responseJSON?.detail : undefined;
  if (typeof detail !== 'object' || detail === null) {
    return {};
  }
  const {code, extra} = detail as {code?: unknown; extra?: {loginUrl?: unknown}};
  return {
    code: typeof code === 'string' ? code : undefined,
    loginUrl: typeof extra?.loginUrl === 'string' ? extra.loginUrl : undefined,
  };
}

/**
 * Why the approver can't hand out an account from the chosen organization. Approving
 * would fail for the same reason, so it's shown before they try.
 */
function ServiceAccountNotice({serviceAccount}: {serviceAccount: ServiceAccountState}) {
  const {error, organization} = serviceAccount;
  if (error) {
    const {code, loginUrl} = getAuthErrorDetail(error);
    if (code === 'sso-required') {
      return (
        <Alert variant="warning" showIcon={false}>
          {loginUrl
            ? tct(
                "Sign in with your organization's single sign-on to authorize a service account. [link:Sign in with SSO]",
                {link: <ExternalLink openInNewTab={false} href={loginUrl} />}
              )
            : t(
                "Sign in with your organization's single sign-on to authorize a service account."
              )}
        </Alert>
      );
    }
    if (code === '2fa-required') {
      return (
        <Alert variant="warning" showIcon={false}>
          {tct(
            'Enable two-factor authentication to authorize a service account. [link:Security settings]',
            {link: <ExternalLink href="/settings/account/security/" />}
          )}
        </Alert>
      );
    }
    return (
      <Alert variant="danger" showIcon={false}>
        {t('Unable to load service accounts.')}
      </Alert>
    );
  }

  if (!serviceAccount.isLoading && serviceAccount.accounts.length === 0 && organization) {
    return (
      <Text size="xs" variant="muted" align="left">
        {tct(
          'No service accounts in this organization can be used for this app. [link:Create a service account]',
          {link: <ExternalLink href={getNewServiceAccountUrl(organization.slug)} />}
        )}
      </Text>
    );
  }
  return null;
}

function ServiceAccountFields({
  disabled,
  organizationScoped,
  serviceAccount,
}: AuthorizeAsCardProps) {
  const organizationFieldId = useId();
  const accountFieldId = useId();
  const {organization, organizations, accounts, selected, error} = serviceAccount;
  const hasNoAccounts = !serviceAccount.isLoading && !error && accounts.length === 0;

  return (
    <Stack gap="lg">
      {!organizationScoped && (
        <Stack gap="xs">
          <Text as="label" htmlFor={organizationFieldId} bold size="sm" align="left">
            {t('Organization')}
          </Text>
          <Select
            id={organizationFieldId}
            value={organization?.id ?? null}
            options={organizations.map(option => ({
              value: option.id,
              label: option.name,
              details: option.slug,
              leadingItems: (
                <Avatar
                  type="letter_avatar"
                  identifier={option.slug}
                  name={option.name}
                  size={16}
                />
              ),
            }))}
            onChange={option => serviceAccount.selectOrganization(option.value)}
            leadingItems={
              organization && (
                <Avatar
                  type="letter_avatar"
                  identifier={organization.slug}
                  name={organization.name}
                  size={16}
                />
              )
            }
            disabled={disabled || organizations.length < 2}
            menuPortalTarget={document.body}
          />
        </Stack>
      )}
      <Stack gap="xs">
        <Text as="label" htmlFor={accountFieldId} bold size="sm" align="left">
          {t('Service account')}
        </Text>
        <Select
          id={accountFieldId}
          value={selected?.id ?? null}
          options={accounts.map(account => ({
            value: account.id,
            label: account.name,
            leadingItems: <IconBot size="sm" />,
          }))}
          onChange={option => serviceAccount.select(option.value)}
          placeholder={
            hasNoAccounts
              ? t('No usable service accounts')
              : t('Choose a service account')
          }
          loading={serviceAccount.isLoading}
          disabled={disabled || hasNoAccounts || !!error}
          menuPortalTarget={document.body}
        />
        <ServiceAccountNotice serviceAccount={serviceAccount} />
        {!error && accounts.length > 0 && organization && (
          <Text size="xs" variant="muted" align="left">
            {organizationScoped
              ? t(
                  'Accounts in %s, the organization selected above. The app acts as this account, with its scopes and projects.',
                  organization.slug
                )
              : tct(
                  'The app acts as this account, with its scopes and projects. Manage it in [link:Settings › Service Accounts].',
                  {link: <ExternalLink href={getServiceAccountsUrl(organization.slug)} />}
                )}
          </Text>
        )}
      </Stack>
    </Stack>
  );
}

/**
 * Lets the approver authorize a service account instead of themselves. The grant is for
 * the account's organization, whatever the application's scoping.
 */
export function AuthorizeAsCard(props: AuthorizeAsCardProps) {
  const {disabled, organizationScoped, serviceAccount} = props;
  const groupName = useId();

  return (
    <Stack gap="sm" role="radiogroup" aria-label={t('Authorize as')}>
      <Text as="p" size="sm" variant="muted" align="left">
        {t('Authorize as…')}
      </Text>
      <ToggleCard
        variant="radio"
        name={groupName}
        value="user"
        padding="lg"
        aria-label={t('Yourself')}
        checked={!serviceAccount.active}
        disabled={disabled}
        onChange={() => serviceAccount.setActive(false)}
      >
        <Flex align="start" gap="md">
          <ToggleCard.Indicator />
          <Stack gap="xs">
            <Text bold size="sm" density="comfortable">
              {t('Yourself')}
            </Text>
            <Text variant="secondary" size="sm" density="comfortable">
              {organizationScoped
                ? t('The app acts as you, with your access to this organization.')
                : t('The app acts as you, with your access to all your organizations.')}
            </Text>
          </Stack>
        </Flex>
      </ToggleCard>
      <ToggleCard
        variant="radio"
        name={groupName}
        value="service-account"
        padding="lg"
        aria-label={t('A service account')}
        checked={serviceAccount.active}
        disabled={disabled}
        onChange={() => serviceAccount.setActive(true)}
        details={<ServiceAccountFields {...props} />}
      >
        <Flex align="start" gap="md">
          <ToggleCard.Indicator />
          <Stack gap="xs">
            <Text bold size="sm" density="comfortable">
              {t('A service account')}
            </Text>
            {!serviceAccount.active && (
              <Text variant="secondary" size="sm" density="comfortable">
                {organizationScoped
                  ? t("Pick one of this organization's service accounts.")
                  : t('Pick an organization, then one of its service accounts.')}
              </Text>
            )}
          </Stack>
        </Flex>
      </ToggleCard>
    </Stack>
  );
}
