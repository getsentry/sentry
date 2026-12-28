import {IconCheckmark} from '@sentry/icons/checkmark';

import {Avatar} from '@sentry/scraps/avatar';
import {LinkButton} from '@sentry/scraps/button';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

import type {OAuthOrganizationSso} from './types';

interface OrganizationSsoCardProps {
  organizations: OAuthOrganizationSso[];
  /** Where to continue after signing in, relative to the current origin. */
  returnTo: string;
}

/**
 * Lists the organizations that require SSO, with a link to complete it for each.
 */
export function OrganizationSsoCard({organizations, returnTo}: OrganizationSsoCardProps) {
  return (
    <Container borderColor="secondary" radius="md" maxHeight="280px" overflowY="auto">
      <Stack as="ul" margin="0" padding="0">
        {organizations.map(organization => (
          <Flex
            as="li"
            key={organization.id}
            align="center"
            justify="between"
            gap="lg"
            padding="lg"
          >
            <Flex align="center" gap="md" flex="1" minWidth="0">
              <Avatar
                type="letter_avatar"
                identifier={organization.slug}
                name={organization.name}
                size={32}
              />
              <Stack gap="2xs" minWidth="0">
                <Text bold ellipsis>
                  {organization.name}
                </Text>
                <Text size="xs" variant="muted" ellipsis>
                  {organization.slug}
                </Text>
              </Stack>
            </Flex>
            {organization.isComplete ? (
              <Flex align="center" gap="xs">
                <IconCheckmark size="xs" variant="success" />
                <Text size="sm" variant="success">
                  {t('Authorized')}
                </Text>
              </Flex>
            ) : (
              <LinkButton
                size="xs"
                href={getLoginUrl(organization, returnTo)}
                aria-label={t('Authorize %s with SSO', organization.name)}
              >
                {t('Authorize')}
              </LinkButton>
            )}
          </Flex>
        ))}
      </Stack>
    </Container>
  );
}

function getLoginUrl({loginUrl}: OAuthOrganizationSso, returnTo: string) {
  // The login URL is absolute for an organization on its own domain, so the return URL
  // must be absolute too.
  const url = new URL(loginUrl, window.location.origin);
  url.searchParams.set('next', new URL(returnTo, window.location.origin).toString());
  return url.toString();
}
