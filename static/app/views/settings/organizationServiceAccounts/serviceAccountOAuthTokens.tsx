import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {openConfirmModal} from '@sentry/scraps/confirm';
import {DateTime} from '@sentry/scraps/dateTime';
import {InfoText} from '@sentry/scraps/info';
import {Stack} from '@sentry/scraps/layout';
import {Pagination} from '@sentry/scraps/pagination';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {t, tn} from 'sentry/locale';
import {selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {getPaginationProps} from 'sentry/utils/pagination';
import {useOrganization} from 'sentry/utils/useOrganization';

import {
  serviceAccountOAuthTokensApiOptions,
  useRevokeServiceAccountOAuthToken,
} from './serviceAccountApi';
import type {ServiceAccount, ServiceAccountOAuthToken} from './types';
import {useCannotManageReason} from './useServiceAccountAccess';

const COLUMNS: TableColumnConfig[] = [
  {key: 'application', width: 'minmax(0, 1fr)'},
  {key: 'scopes', width: 'max-content'},
  {key: 'authorized', width: 'max-content'},
  {key: 'actions', width: 'max-content'},
];

/** Applications someone authorized over OAuth to act as the account. Hidden when there are none. */
export function ServiceAccountOAuthTokens({account}: {account: ServiceAccount}) {
  const organization = useOrganization();
  const cannotManageReason = useCannotManageReason(account);
  const [cursor, setCursor] = useState<string | undefined>();
  const {data} = useQuery({
    ...serviceAccountOAuthTokensApiOptions(organization, account.id, {cursor}),
    select: selectJsonWithHeaders,
  });
  const tokens = data?.json ?? [];
  const revokeToken = useRevokeServiceAccountOAuthToken(organization, account.id);

  if (tokens.length === 0 && !cursor) {
    return null;
  }

  const confirmRevoke = (token: ServiceAccountOAuthToken) =>
    openConfirmModal({
      header: t('Revoke access for %s?', token.applicationName),
      message: t(
        '%s will no longer be able to act as this service account. Revocation may take a short time to take effect. You can’t undo this.',
        token.applicationName
      ),
      confirmText: t('Revoke Access'),
      priority: 'danger',
      isDangerous: true,
      errorMessage: t('Unable to revoke access. Try again.'),
      onConfirm: () =>
        revokeToken.mutateAsync(token.id).then(() => {
          toast.success(t('Access revoked.'));
        }),
    });

  const disabledProps = cannotManageReason
    ? {disabled: true, tooltipProps: {title: cannotManageReason}}
    : {};

  return (
    <Stack gap="lg">
      <Stack gap="xs">
        <Heading as="h3">{t('Authorized Applications')}</Heading>
        <Text variant="muted">
          {t(
            'Applications that were authorized with OAuth to call the Sentry API as this service account.'
          )}
        </Text>
      </Stack>

      <Table
        columns={COLUMNS}
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>{t('Application')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Scopes')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Authorized')}</Table.HeaderCell>
            <Table.HeaderCell />
          </Table.HeaderRow>
        }
      >
        {tokens.map(token => (
          <Table.Row key={token.id}>
            <Table.RowCell>
              <Text bold ellipsis>
                {token.applicationName}
              </Text>
            </Table.RowCell>
            <Table.RowCell>
              <InfoText
                title={
                  <Stack gap="2xs">
                    {token.scopes.map(scope => (
                      <Text key={scope} size="sm" monospace>
                        {scope}
                      </Text>
                    ))}
                  </Stack>
                }
              >
                {tn('%s scope', '%s scopes', token.scopes.length)}
              </InfoText>
            </Table.RowCell>
            <Table.RowCell>
              <Text>
                <DateTime date={token.dateCreated} mode="date" year="always" />
              </Text>
            </Table.RowCell>
            <Table.RowCell>
              <Button
                size="sm"
                onClick={() => confirmRevoke(token)}
                aria-label={t('Revoke access for %s', token.applicationName)}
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
    </Stack>
  );
}
