import {useState} from 'react';
import {IconAdd} from '@sentry/icons/add';
import {useQuery} from '@tanstack/react-query';
import moment from 'moment-timezone';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {openConfirmModal} from '@sentry/scraps/confirm';
import {DateTime} from '@sentry/scraps/dateTime';
import {EmptyState} from '@sentry/scraps/emptyState';
import {InfoText} from '@sentry/scraps/info';
import {Flex, Stack} from '@sentry/scraps/layout';
import {openModal} from '@sentry/scraps/modal';
import {Pagination} from '@sentry/scraps/pagination';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {TimeSince} from 'sentry/components/timeSince';
import {t, tn} from 'sentry/locale';
import {selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {getPaginationProps} from 'sentry/utils/pagination';
import {capitalize} from 'sentry/utils/string/capitalize';
import {useOrganization} from 'sentry/utils/useOrganization';
import {tokenPreview} from 'sentry/views/settings/organizationAuthTokens/tokenUtils';

import {CreateTokenModal} from './createTokenModal';
import {NewTokenModal} from './newTokenModal';
import {
  serviceAccountTokensApiOptions,
  useRevokeServiceAccountToken,
} from './serviceAccountApi';
import {ServiceAccountAuthorizedApplications} from './serviceAccountAuthorizedApplications';
import type {ServiceAccount, ServiceAccountToken} from './types';
import {useCannotManageReason} from './useServiceAccountAccess';

// The other columns never shrink, so on narrower screens the name column needs a
// floor and the least useful columns drop out to make room for it.
const COLUMNS: TableColumnConfig[] = [
  {key: 'name', width: 'minmax(100px, 1fr)'},
  {key: 'token', width: 'max-content'},
  {key: 'scopes', width: 'max-content'},
  {key: 'created', visible: {'3xl': true}, width: 'max-content'},
  {key: 'lastUsed', visible: {'2xl': true}, width: 'max-content'},
  {key: 'expires', width: 'max-content'},
  {key: 'actions', width: 'max-content'},
];

const EXPIRING_SOON_DAYS = 7;
const SERVICE_ACCOUNT_TOKEN_PREFIX = 'sntrym_';

function TokenScopes({
  token,
  accountScopes,
}: {
  accountScopes: string[];
  token: ServiceAccountToken;
}) {
  // Each request gets only the token scopes that the account still has.
  const accountScopeSet = new Set(accountScopes);
  const activeScopes = token.scopes.filter(scope => accountScopeSet.has(scope));
  const removedScopes = token.scopes.filter(scope => !accountScopeSet.has(scope));

  const scopeList = (
    <Stack gap="sm">
      {activeScopes.length > 0 && (
        <Stack gap="2xs">
          {activeScopes.map(scope => (
            <Text key={scope} size="sm" monospace>
              {scope}
            </Text>
          ))}
        </Stack>
      )}
      {removedScopes.length > 0 && (
        <Stack gap="2xs">
          <Text size="sm" bold>
            {t('Removed from the account:')}
          </Text>
          {removedScopes.map(scope => (
            <Text key={scope} size="sm" monospace variant="muted" strikethrough>
              {scope}
            </Text>
          ))}
          <Text size="sm" variant="muted">
            {t(
              'The token can’t use these now. It gets them back if you add them to the account again.'
            )}
          </Text>
        </Stack>
      )}
    </Stack>
  );

  if (removedScopes.length > 0) {
    return (
      <InfoText aria-label={t('Token permissions')} title={scopeList} variant="warning">
        {t('%s of %s scopes', activeScopes.length, token.scopes.length)}
      </InfoText>
    );
  }
  const hasAccountScopes = accountScopes.length === token.scopes.length;
  return (
    <InfoText aria-label={t('Token permissions')} title={scopeList}>
      {hasAccountScopes
        ? t('Same as account')
        : tn('%s scope', '%s scopes', token.scopes.length)}
    </InfoText>
  );
}

function TokenExpiry({dateExpires}: {dateExpires: string | null}) {
  if (!dateExpires) {
    return <Text variant="muted">{t('Never')}</Text>;
  }
  const expires = moment(dateExpires);
  if (expires.isBefore(moment())) {
    return <Tag variant="danger">{t('Expired')}</Tag>;
  }
  if (expires.diff(moment(), 'days') < EXPIRING_SOON_DAYS) {
    return <Tag variant="warning">{capitalize(expires.fromNow())}</Tag>;
  }
  return (
    <Text>
      <DateTime date={dateExpires} mode="date" year="always" />
    </Text>
  );
}

export function ServiceAccountTokens({account}: {account: ServiceAccount}) {
  const organization = useOrganization();
  const cannotManageReason = useCannotManageReason(account);
  const [cursor, setCursor] = useState<string | undefined>();
  const {data, isPending, isError, refetch} = useQuery({
    ...serviceAccountTokensApiOptions(organization, account.id, {cursor}),
    select: selectJsonWithHeaders,
  });
  // Tokens issued to OAuth applications are listed by application below instead.
  const tokens = (data?.json ?? []).filter(token => !token.application);
  const revokeToken = useRevokeServiceAccountToken(organization, account.id);

  const openCreateToken = () =>
    openModal(deps => (
      <CreateTokenModal
        {...deps}
        account={account}
        onCreated={token =>
          // Clicking outside or pressing Escape would lose the only copy of the token.
          openModal(newTokenDeps => <NewTokenModal {...newTokenDeps} token={token} />, {
            closeEvents: 'none',
          })
        }
      />
    ));

  const confirmRevoke = (token: ServiceAccountToken) =>
    openConfirmModal({
      header: t('Revoke %s?', token.name),
      message: t(
        'Revoke %s? Revocation may take a short time to take effect. You can’t undo this.',
        tokenPreview(token.tokenLastCharacters, SERVICE_ACCOUNT_TOKEN_PREFIX)
      ),
      confirmText: t('Revoke Token'),
      priority: 'danger',
      isDangerous: true,
      errorMessage: t('Unable to revoke token. Try again.'),
      onConfirm: () =>
        revokeToken.mutateAsync(token.id).then(() => {
          toast.success(t('Token revoked.'));
        }),
    });

  const disabledProps = cannotManageReason
    ? {disabled: true, tooltipProps: {title: cannotManageReason}}
    : {};

  const createButton = (
    <Button
      variant="primary"
      size="sm"
      icon={<IconAdd />}
      onClick={openCreateToken}
      {...disabledProps}
    >
      {t('Create Token')}
    </Button>
  );

  const hasTokens = tokens.length > 0;

  return (
    <Stack gap="lg">
      <Flex justify="between" align="center" gap="md">
        <Stack gap="xs">
          <Heading as="h3">{t('Access Tokens')}</Heading>
          <Text variant="muted">
            {t(
              'Use a token to call the Sentry API as this service account. A token can’t do more than its account.'
            )}
          </Text>
        </Stack>
        {hasTokens && createButton}
      </Flex>

      <Table
        columns={COLUMNS}
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>{t('Name')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Token')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Scopes')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Created')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Last used')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Expires')}</Table.HeaderCell>
            <Table.HeaderCell />
          </Table.HeaderRow>
        }
      >
        {isError && (
          <Table.Error message={t('Failed to load tokens.')} onRetry={refetch} />
        )}
        {!isError && isPending && <Table.Loading />}
        {!isError && !isPending && !hasTokens && (
          <Table.Empty>
            <EmptyState
              title={t('No tokens yet')}
              description={t(
                'Create a token to use this service account from CI, scripts or other tools.'
              )}
              action={createButton}
            />
          </Table.Empty>
        )}
        {tokens.map(token => (
          <Table.Row key={token.id}>
            <Table.RowCell>
              <Stack gap="2xs" minWidth="0">
                <Text bold ellipsis>
                  {token.name}
                </Text>
                {token.application && (
                  <Text size="xs" variant="muted" ellipsis>
                    {t('Authorized for %s', token.application.name)}
                  </Text>
                )}
              </Stack>
            </Table.RowCell>
            <Table.RowCell>
              <Text variant="muted" monospace>
                {tokenPreview(token.tokenLastCharacters, SERVICE_ACCOUNT_TOKEN_PREFIX)}
              </Text>
            </Table.RowCell>
            <Table.RowCell>
              <TokenScopes token={token} accountScopes={account.scopes} />
            </Table.RowCell>
            <Table.RowCell>
              <Text>
                <DateTime date={token.dateCreated} mode="date" year="always" />
              </Text>
            </Table.RowCell>
            <Table.RowCell>
              {token.dateLastUsed ? (
                <TimeSince date={token.dateLastUsed} />
              ) : (
                <Text variant="muted">{t('Never')}</Text>
              )}
            </Table.RowCell>
            <Table.RowCell>
              <TokenExpiry dateExpires={token.dateExpires} />
            </Table.RowCell>
            <Table.RowCell>
              <Button
                size="sm"
                onClick={() => confirmRevoke(token)}
                aria-label={t('Revoke %s', token.name)}
                {...disabledProps}
              >
                {t('Revoke')}
              </Button>
            </Table.RowCell>
          </Table.Row>
        ))}
      </Table>
      <Pagination
        {...getPaginationProps(data?.headers.Link)}
        onCursor={nextCursor => setCursor(nextCursor)}
      />

      {hasTokens && (
        <Text size="sm" variant="muted">
          {t(
            'To rotate a token, create a new one, switch your tools to it, then revoke the old one.'
          )}
        </Text>
      )}

      <ServiceAccountAuthorizedApplications
        organization={organization}
        serviceAccountId={account.id}
        cannotManageReason={cannotManageReason}
        onRevoke={tokenId => revokeToken.mutateAsync(tokenId)}
      />
    </Stack>
  );
}
