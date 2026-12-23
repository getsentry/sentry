import {IconAdd} from '@sentry/icons/add';
import {IconBot} from '@sentry/icons/bot';

import {Button} from '@sentry/scraps/button';
import {CompactSelect, MenuComponents} from '@sentry/scraps/compactSelect';
import {Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {t, tn} from 'sentry/locale';
import {getNewServiceAccountUrl} from 'sentry/views/settings/organizationServiceAccounts/paths';

import {OrganizationConsentCard} from './organizationConsentCard';
import type {OAuthOrganization} from './types';
import type {useOAuthServiceAccount} from './useOAuthServiceAccount';

interface ActingAsConsentCardProps {
  disabled: boolean;
  serviceAccount: ReturnType<typeof useOAuthServiceAccount>;
}

function ServiceAccountSelect({
  disabled,
  organization,
  serviceAccount,
}: ActingAsConsentCardProps & {organization: OAuthOrganization}) {
  const {selected} = serviceAccount;
  return (
    <Flex
      align="center"
      justify="between"
      gap="lg"
      borderColor="secondary"
      radius="md"
      padding="lg"
    >
      <Flex align="center" gap="md" flex="1" minWidth="0">
        <IconBot size="lg" />
        <Stack gap="2xs" minWidth="0">
          <Text bold ellipsis variant={selected ? undefined : 'muted'}>
            {selected?.name ?? t('No service account chosen')}
          </Text>
          <Text size="xs" variant="muted" ellipsis>
            {t('Service account')}
          </Text>
        </Stack>
      </Flex>
      <CompactSelect
        value={selected?.id}
        options={serviceAccount.options.map(option => ({
          value: option.id,
          label: option.name,
          disabled: option.missingScopes.length > 0,
          details:
            option.missingScopes.length > 0
              ? tn(
                  'Lacks %s requested permission',
                  'Lacks %s requested permissions',
                  option.missingScopes.length
                )
              : undefined,
          leadingItems: <IconBot size="sm" />,
        }))}
        onChange={option => serviceAccount.select(option.value)}
        disabled={disabled}
        loading={serviceAccount.isPending}
        emptyMessage={
          serviceAccount.isError
            ? t('Unable to load service accounts.')
            : t('No service accounts in this organization.')
        }
        search
        menuTitle={t('Service account')}
        menuWidth={300}
        position="bottom-end"
        menuFooter={
          <MenuComponents.CTALinkButton
            external
            icon={<IconAdd />}
            href={getNewServiceAccountUrl(organization.slug)}
          >
            {t('New service account')}
          </MenuComponents.CTALinkButton>
        }
        trigger={triggerProps => (
          <OverlayTrigger.Button
            {...triggerProps}
            size="xs"
            variant="transparent"
            aria-label={t('Choose a service account')}
          >
            {selected ? t('Change') : t('Choose')}
          </OverlayTrigger.Button>
        )}
      />
    </Flex>
  );
}

/**
 * Lets the approver authorize a service account instead of themselves. It stays one
 * quiet button until they choose to, then asks for the account's organization and the
 * account. The grant is for that organization, whatever the application's scoping.
 */
export function ActingAsConsentCard(props: ActingAsConsentCardProps) {
  const {disabled, serviceAccount} = props;
  const {organization} = serviceAccount;

  if (!serviceAccount.active || !organization) {
    return (
      <Flex justify="end">
        <Button
          size="xs"
          variant="transparent"
          disabled={disabled}
          onClick={() => serviceAccount.setActive(true)}
        >
          {t('Use a service account instead')}
        </Button>
      </Flex>
    );
  }

  return (
    <Stack gap="sm">
      <Flex align="center" justify="between" gap="md">
        <Text as="p" size="sm" variant="muted" align="left">
          {t('Acting as a service account in…')}
        </Text>
        <Button
          size="xs"
          variant="transparent"
          disabled={disabled}
          onClick={() => serviceAccount.setActive(false)}
        >
          {t('Use your account instead')}
        </Button>
      </Flex>
      <OrganizationConsentCard
        organization={organization}
        organizations={serviceAccount.organizations}
        disabled={disabled}
        onChange={serviceAccount.selectOrganization}
      />
      <ServiceAccountSelect {...props} organization={organization} />
      <Text size="xs" variant="muted" align="left">
        {t(
          'The application acts as this service account, not as you, and only in its organization.'
        )}
      </Text>
    </Stack>
  );
}
