import {IconAdd} from '@sentry/icons/add';
import {IconBot} from '@sentry/icons/bot';

import {CompactSelect, MenuComponents} from '@sentry/scraps/compactSelect';
import {Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {t, tn} from 'sentry/locale';
import {getNewServiceAccountUrl} from 'sentry/views/settings/organizationServiceAccounts/paths';

import type {OAuthOrganization} from './types';
import type {useOAuthServiceAccount} from './useOAuthServiceAccount';

// The menu value for the approver. Service account IDs are numeric, so it can't collide.
const SELF = 'self';

interface ActingAsConsentCardProps {
  disabled: boolean;
  organization: OAuthOrganization;
  serviceAccount: ReturnType<typeof useOAuthServiceAccount>;
}

function ActingAsSelect({
  disabled,
  label,
  organization,
  serviceAccount,
}: ActingAsConsentCardProps & {label: string}) {
  return (
    <CompactSelect
      value={serviceAccount.selected?.id ?? SELF}
      options={[
        {key: 'self', options: [{value: SELF, label: t('Yourself')}]},
        {
          key: 'service-accounts',
          label: t('Service accounts'),
          options: serviceAccount.options.map(option => ({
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
          })),
        },
      ]}
      onChange={option =>
        serviceAccount.select(option.value === SELF ? null : option.value)
      }
      disabled={disabled}
      search
      menuTitle={t('Acting as')}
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
          aria-label={t('Change who the application acts as')}
        >
          {label}
        </OverlayTrigger.Button>
      )}
    />
  );
}

/**
 * Lets the approver authorize a service account instead of themselves. It stays one
 * quiet line until they choose one.
 */
export function ActingAsConsentCard(props: ActingAsConsentCardProps) {
  const {selected} = props.serviceAccount;

  if (!selected) {
    return (
      <Flex justify="end">
        <ActingAsSelect {...props} label={t('Use a service account instead')} />
      </Flex>
    );
  }

  return (
    <Stack gap="sm">
      <Text as="p" size="sm" variant="muted" align="left">
        {t('Acting as…')}
      </Text>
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
            <Text bold ellipsis>
              {selected.name}
            </Text>
            <Text size="xs" variant="muted" ellipsis>
              {t('Service account')}
            </Text>
          </Stack>
        </Flex>
        <ActingAsSelect {...props} label={t('Change')} />
      </Flex>
      <Text size="xs" variant="muted" align="left">
        {t('The application acts as this service account, not as you.')}
      </Text>
    </Stack>
  );
}
