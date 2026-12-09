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
  serviceAccountOAuthApplicationsApiOptions,
  useRevokeServiceAccountOAuthApplication,
} from './serviceAccountApi';
import type {ServiceAccount, ServiceAccountOAuthApplication} from './types';
import {useCannotManageReason} from './useServiceAccountAccess';

const COLUMNS: TableColumnConfig[] = [
  {key: 'application', width: 'minmax(0, 1fr)'},
  {key: 'scopes', width: 'max-content'},
  {key: 'authorized', width: 'max-content'},
  {key: 'actions', width: 'max-content'},
];

/** Applications authorized over OAuth to act as the account. Hidden while there are none. */
export function ServiceAccountOAuthApplications({account}: {account: ServiceAccount}) {
  const organization = useOrganization();
  const cannotManageReason = useCannotManageReason(account);
  const [cursor, setCursor] = useState<string | undefined>();
  const {data, isPending, isError, refetch} = useQuery({
    ...serviceAccountOAuthApplicationsApiOptions(organization, account.id, {cursor}),
    select: selectJsonWithHeaders,
  });
  const applications = data?.json ?? [];
  const revoke = useRevokeServiceAccountOAuthApplication(organization, account.id);

  if (isPending || (!isError && applications.length === 0 && !cursor)) {
    return null;
  }

  const confirmRevoke = (application: ServiceAccountOAuthApplication) =>
    openConfirmModal({
      header: t('Revoke %s?', application.name),
      message: t(
        '%s will no longer be able to act as this service account. Revocation may take a short time to take effect. You can’t undo this.',
        application.name
      ),
      confirmText: t('Revoke'),
      priority: 'danger',
      isDangerous: true,
      errorMessage: t('Unable to revoke access. Try again.'),
      onConfirm: () =>
        revoke.mutateAsync(application.id).then(() => {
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
          {t('Applications authorized to act as this service account.')}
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
        {isError && (
          <Table.Error
            message={t('Failed to load authorized applications.')}
            onRetry={refetch}
          />
        )}
        {applications.map(application => (
          <Table.Row key={application.id}>
            <Table.RowCell>
              <Text bold ellipsis>
                {application.name}
              </Text>
            </Table.RowCell>
            <Table.RowCell>
              <InfoText
                title={
                  <Stack gap="2xs">
                    {application.scopes.map(scope => (
                      <Text key={scope} size="sm" monospace>
                        {scope}
                      </Text>
                    ))}
                  </Stack>
                }
              >
                {tn('%s scope', '%s scopes', application.scopes.length)}
              </InfoText>
            </Table.RowCell>
            <Table.RowCell>
              <Text>
                <DateTime date={application.dateAuthorized} mode="date" year="always" />
              </Text>
            </Table.RowCell>
            <Table.RowCell>
              <Button
                size="sm"
                onClick={() => confirmRevoke(application)}
                aria-label={t('Revoke %s', application.name)}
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
