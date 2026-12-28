import {IconCheckmark} from '@sentry/icons/checkmark';

import {Button} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import type {TokenSsoOrganization} from 'sentry/types/user';

const STATUS_LABELS: Record<TokenSsoOrganization['status'], string> = {
  authorized: t('Authorized'),
  legacy: t('Has access for now'),
  unauthorized: t('No access'),
  replace: t('No access. Create a new token.'),
};

interface TokenSsoOrganizationsProps {
  organizations: TokenSsoOrganization[];
  isAuthorizing?: boolean;
  /** Shows a button for each organization that the token can be authorized for. */
  onAuthorize?: (organization: TokenSsoOrganization) => void;
}

/**
 * Lists the organizations that require SSO, and whether a token can access each one.
 */
export function TokenSsoOrganizations({
  organizations,
  isAuthorizing,
  onAuthorize,
}: TokenSsoOrganizationsProps) {
  return (
    <Stack as="ul" margin="0" padding="0" gap="md" width="100%">
      {organizations.map(organization => {
        const {id, name, status} = organization;
        const canAuthorize = status === 'legacy' || status === 'unauthorized';
        return (
          <Flex as="li" key={id} align="center" justify="between" gap="lg">
            <Stack gap="2xs" minWidth="0">
              <Text wordBreak="break-word">{name}</Text>
              <Flex align="center" gap="xs">
                {status === 'authorized' && <IconCheckmark size="xs" variant="success" />}
                <Text size="sm" variant={status === 'authorized' ? 'success' : 'muted'}>
                  {STATUS_LABELS[status]}
                </Text>
              </Flex>
            </Stack>
            {onAuthorize && canAuthorize && (
              <Button
                size="xs"
                disabled={isAuthorizing}
                onClick={() => onAuthorize(organization)}
                aria-label={t('Authorize %s with SSO', name)}
              >
                {t('Authorize')}
              </Button>
            )}
          </Flex>
        );
      })}
    </Stack>
  );
}
