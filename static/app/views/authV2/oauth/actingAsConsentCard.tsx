import {useState} from 'react';
import {IconAdd} from '@sentry/icons/add';
import {IconBot} from '@sentry/icons/bot';

import {Alert} from '@sentry/scraps/alert';
import {Avatar} from '@sentry/scraps/avatar';
import {Button} from '@sentry/scraps/button';
import {CompactSelect, MenuComponents} from '@sentry/scraps/compactSelect';
import {Input} from '@sentry/scraps/input';
import {Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {t, tn} from 'sentry/locale';
import type {AvatarUser} from 'sentry/types/user';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';

import type {OAuthOrganization} from './types';
import type {ServiceAccountOption} from './useOAuthServiceAccount';

const MAX_NAME_LENGTH = 64;
// The menu value for the approver. Service account IDs are numeric, so it can't collide.
const SELF = 'self';

interface ActingAsConsentCardProps {
  /** Suggested name for a new service account. */
  defaultName: string;
  disabled: boolean;
  organization: OAuthOrganization;
  serviceAccount: {
    create: (name: string, onCreated: () => void) => void;
    createError: Error | null;
    isCreating: boolean;
    options: ServiceAccountOption[];
    resetCreate: () => void;
    select: (serviceAccountId: string | null) => void;
    selected: ServiceAccountOption | undefined;
    setIsDrafting: (isDrafting: boolean) => void;
  };
  user: AvatarUser;
}

export function ActingAsConsentCard({
  defaultName,
  disabled,
  organization,
  serviceAccount,
  user,
}: ActingAsConsentCardProps) {
  const [draftName, setDraftName] = useState<string | null>(null);
  const {selected} = serviceAccount;
  const userName = user.name || user.email || t('You');

  const stopDrafting = () => {
    setDraftName(null);
    serviceAccount.resetCreate();
    serviceAccount.setIsDrafting(false);
  };

  if (draftName !== null) {
    const name = draftName.trim();
    const submit = () => name && serviceAccount.create(name, stopDrafting);
    return (
      <Stack gap="md" borderColor="secondary" radius="md" padding="lg">
        <Flex align="center" gap="md">
          <Input
            autoFocus
            aria-label={t('Service account name')}
            placeholder={t('Service account name')}
            size="sm"
            value={draftName}
            maxLength={MAX_NAME_LENGTH}
            disabled={disabled || serviceAccount.isCreating}
            onChange={event => setDraftName(event.target.value)}
            // Enter would otherwise submit the consent form around this card.
            onKeyDown={event => {
              if (event.key === 'Enter') {
                event.preventDefault();
                submit();
              }
            }}
          />
          <Button
            size="sm"
            variant="primary"
            busy={serviceAccount.isCreating}
            disabled={disabled || !name}
            onClick={submit}
          >
            {t('Create')}
          </Button>
          <Button size="sm" disabled={serviceAccount.isCreating} onClick={stopDrafting}>
            {t('Cancel')}
          </Button>
        </Flex>
        <Text size="xs" variant="muted" align="left">
          {t(
            'It gets the permissions this application requests, on every project in %s. You can change that later in organization settings.',
            organization.name
          )}
        </Text>
        {serviceAccount.createError && (
          <Alert variant="danger">
            {getRequestErrorUserMessage(serviceAccount.createError)}
          </Alert>
        )}
      </Stack>
    );
  }

  return (
    <Stack gap="sm">
      <Flex
        align="center"
        justify="between"
        gap="lg"
        borderColor="secondary"
        radius="md"
        padding="lg"
      >
        <Flex align="center" gap="md" flex="1" minWidth="0">
          <Avatar
            type="letter_avatar"
            identifier={selected ? `service-account:${selected.id}` : (user.email ?? '')}
            name={selected ? selected.name : userName}
            size={32}
          />
          <Stack gap="2xs" minWidth="0">
            <Text bold ellipsis>
              {selected ? selected.name : userName}
            </Text>
            <Text size="xs" variant="muted" ellipsis>
              {selected ? t('Service account') : t('Yourself')}
            </Text>
          </Stack>
        </Flex>
        <CompactSelect
          value={selected?.id ?? SELF}
          options={[
            {
              key: 'self',
              options: [
                {
                  value: SELF,
                  label: userName,
                  details: t('Yourself'),
                  leadingItems: (
                    <Avatar
                      type="letter_avatar"
                      identifier={user.email ?? ''}
                      name={userName}
                      size={20}
                    />
                  ),
                },
              ],
            },
            {
              key: 'service-accounts',
              label: t('Service accounts'),
              options: serviceAccount.options.map(option => ({
                value: option.id,
                label: option.name,
                textValue: option.name,
                disabled: option.missingScopes.length > 0,
                details:
                  option.missingScopes.length > 0
                    ? tn(
                        'Lacks %s requested permission',
                        'Lacks %s requested permissions',
                        option.missingScopes.length
                      )
                    : undefined,
                tooltip:
                  option.missingScopes.length > 0
                    ? t('Missing: %s', option.missingScopes.join(', '))
                    : undefined,
                leadingItems: <IconBot size="sm" />,
              })),
            },
          ]}
          onChange={option =>
            serviceAccount.select(option.value === SELF ? null : option.value)
          }
          disabled={disabled}
          search={serviceAccount.options.length > 5}
          menuTitle={t('Authorize as')}
          menuWidth={320}
          position="bottom-end"
          menuFooter={({closeOverlay}) => (
            <MenuComponents.CTAButton
              icon={<IconAdd />}
              onClick={() => {
                closeOverlay();
                setDraftName(defaultName);
                serviceAccount.setIsDrafting(true);
              }}
            >
              {t('New service account')}
            </MenuComponents.CTAButton>
          )}
          trigger={triggerProps => (
            <OverlayTrigger.Button {...triggerProps} size="xs" variant="transparent">
              {t('Change')}
            </OverlayTrigger.Button>
          )}
        />
      </Flex>
      {selected && (
        <Text size="xs" variant="muted" align="left">
          {t(
            'The application will act as this service account, not as you. Its access continues if your own changes.'
          )}
        </Text>
      )}
    </Stack>
  );
}
