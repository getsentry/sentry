import {useId} from 'react';

import {Avatar} from '@sentry/scraps/avatar';
import {LinkButton} from '@sentry/scraps/button';
import {Checkbox} from '@sentry/scraps/checkbox';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import {localizeDomain} from 'sentry/utils/resolveRoute';

import type {TokenOrganizationOption} from './types';
import type {OrganizationSelection} from './useOrganizationSelection';

// Ends in the middle of a row, so a longer list visibly continues.
const MAX_HEIGHT = '274px';

interface OrganizationPickerProps {
  /** Where to come back to after an organization's SSO, relative to the current origin. */
  returnTo: string;
  selection: OrganizationSelection;
  disabled?: boolean;
  /** Called before the user leaves for an organization's SSO. */
  onLeave?: () => void;
}

/**
 * Lists the user's organizations. One that requires SSO can be selected after completing it.
 */
export function OrganizationPicker({
  returnTo,
  selection,
  disabled = false,
  onLeave,
}: OrganizationPickerProps) {
  const {options, selectedIds, onChange} = selection;

  return (
    // A zero minimum lets long names truncate instead of widening the parent.
    <Grid columns="minmax(0, 1fr)" gap="md">
      {options.length > 0 && (
        <Container
          borderColor="secondary"
          radius="md"
          width="100%"
          maxHeight={MAX_HEIGHT}
          overflowY="auto"
        >
          <Stack as="ul" margin="0" padding="xs 0" aria-label={t('Organizations')}>
            {options.map(option => (
              <OrganizationRow
                key={option.id}
                option={option}
                returnTo={returnTo}
                checked={selectedIds.includes(option.id)}
                canSelect={selection.isSelectable(option)}
                disabled={disabled}
                onToggle={checked =>
                  onChange(
                    checked
                      ? [...selectedIds, option.id]
                      : selectedIds.filter(id => id !== option.id)
                  )
                }
                onAuthorize={() => {
                  // So that it's selected when they come back.
                  selection.saveDraft([...selectedIds, option.id]);
                  onLeave?.();
                }}
              />
            ))}
          </Stack>
        </Container>
      )}
      {selectedIds.length === 0 && (
        <Text as="p" size="sm" variant="muted">
          {options.length > 0
            ? t('Choose at least one organization to give access to its data.')
            : t("You aren't a member of any organization.")}
        </Text>
      )}
    </Grid>
  );
}

interface OrganizationRowProps {
  canSelect: boolean;
  checked: boolean;
  disabled: boolean;
  onAuthorize: () => void;
  onToggle: (checked: boolean) => void;
  option: TokenOrganizationOption;
  returnTo: string;
}

function OrganizationRow({
  option,
  returnTo,
  checked,
  canSelect,
  disabled,
  onToggle,
  onAuthorize,
}: OrganizationRowProps) {
  const id = useId();

  return (
    <Flex as="li" align="center" justify="between" gap="lg" padding="xs lg" height="36px">
      <Flex
        as="label"
        htmlFor={id}
        align="center"
        gap="md"
        flex="1"
        minWidth="0"
        margin="0"
      >
        <Checkbox
          id={id}
          checked={checked}
          aria-label={option.name}
          disabled={disabled || !canSelect}
          onChange={event => onToggle(event.target.checked)}
        />
        <Avatar
          type="letter_avatar"
          identifier={option.slug}
          name={option.name}
          size={20}
        />
        <Text ellipsis variant={canSelect ? 'primary' : 'muted'}>
          {option.name}
        </Text>
      </Flex>
      {!canSelect && (
        <LinkButton
          size="xs"
          href={getSsoUrl(option.slug, returnTo)}
          disabled={disabled}
          onClick={onAuthorize}
          aria-label={t('Authorize %s with SSO', option.name)}
        >
          {t('Authorize')}
        </LinkButton>
      )}
    </Flex>
  );
}

/** The URL to complete an organization's SSO and come back. */
export function getSsoUrl(organizationSlug: string, returnTo: string) {
  const {origin} = window.location;
  const {customerDomain, links} = ConfigStore.getState();
  const url = new URL(
    `/auth/login/${encodeURIComponent(organizationSlug)}/`,
    // An organization's own domain opens only that organization's login page.
    customerDomain ? localizeDomain(links.sentryUrl) : origin
  );
  // Offers SSO also to an owner who can access the organization without it.
  url.searchParams.set('link', '1');
  url.searchParams.set('next', new URL(returnTo, origin).toString());
  return url.toString();
}
