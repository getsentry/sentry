import {useInfiniteQuery} from '@tanstack/react-query';

import {FeatureBadge, Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {openConfirmModal} from '@sentry/scraps/confirm';
import {DateTime} from '@sentry/scraps/dateTime';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {useFetchAllPages} from 'sentry/utils/api/apiFetch';

import {serviceAccountTokensInfiniteOptions} from './serviceAccountApi';
import type {ServiceAccountToken} from './types';

const COLUMNS: TableColumnConfig[] = [
  {key: 'application', width: 'minmax(100px, 1fr)'},
  {key: 'scopes', width: 'minmax(0, 2fr)'},
  {key: 'authorized', width: 'max-content'},
  {key: 'actions', width: 'max-content'},
];

interface AuthorizedApplication {
  /** When the application was first authorized for the account. */
  dateAuthorized: string;
  id: string;
  name: string;
  scopes: string[];
  tokens: ServiceAccountToken[];
}

/** Each approval issues its own token, so one application can hold several. */
function groupByApplication(tokens: ServiceAccountToken[]): AuthorizedApplication[] {
  const applications = new Map<string, AuthorizedApplication>();
  for (const token of tokens) {
    if (!token.application) {
      continue;
    }
    const existing = applications.get(token.application.id);
    if (existing) {
      existing.tokens.push(token);
      existing.scopes = [...new Set([...existing.scopes, ...token.scopes])].toSorted();
      if (token.dateCreated < existing.dateAuthorized) {
        existing.dateAuthorized = token.dateCreated;
      }
    } else {
      applications.set(token.application.id, {
        id: token.application.id,
        name: token.application.name,
        scopes: token.scopes.toSorted(),
        dateAuthorized: token.dateCreated,
        tokens: [token],
      });
    }
  }
  return [...applications.values()];
}

interface ServiceAccountAuthorizedApplicationsProps {
  cannotManageReason: string | null;
  onRevoke: (tokenId: string) => Promise<unknown>;
  organization: Organization;
  serviceAccountId: string;
}

export function ServiceAccountAuthorizedApplications({
  cannotManageReason,
  onRevoke,
  organization,
  serviceAccountId,
}: ServiceAccountAuthorizedApplicationsProps) {
  // Load every page so each row, and its Revoke, covers all of the app's tokens.
  const tokensQuery = useInfiniteQuery(
    serviceAccountTokensInfiniteOptions(organization, serviceAccountId)
  );
  useFetchAllPages({result: tokensQuery});

  if (!tokensQuery.data || tokensQuery.hasNextPage || tokensQuery.isFetchingNextPage) {
    return null;
  }

  const applications = groupByApplication(
    tokensQuery.data.pages.flatMap(page => page.json)
  );
  if (applications.length === 0) {
    return null;
  }

  const disabledProps = cannotManageReason
    ? {disabled: true, tooltipProps: {title: cannotManageReason}}
    : {};

  const confirmRevoke = (application: AuthorizedApplication) =>
    openConfirmModal({
      title: t('Revoke %s?', application.name),
      message: t(
        'Revoking deletes the app’s tokens for this account and any approvals it hasn’t exchanged yet. You can’t undo this.'
      ),
      confirmText: t('Revoke Access'),
      priority: 'danger',
      isDangerous: true,
      errorMessage: t('Unable to revoke access. Try again.'),
      onConfirm: () =>
        Promise.all(application.tokens.map(token => onRevoke(token.id))).then(() => {
          toast.success(t('Access revoked.'));
        }),
    });

  return (
    <Stack gap="lg" paddingTop="xl">
      <Stack gap="xs">
        <Flex align="center" gap="sm">
          <Heading as="h3">{t('Authorized Applications')}</Heading>
          <FeatureBadge type="new" />
        </Flex>
        <Text variant="muted">
          {t('Applications that act as this service account through OAuth.')}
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
        {applications.map(application => (
          <Table.Row key={application.id}>
            <Table.RowCell>
              <Text bold ellipsis>
                {application.name}
              </Text>
            </Table.RowCell>
            <Table.RowCell>
              <Flex gap="xs" wrap="wrap">
                {application.scopes.map(scope => (
                  <Tag key={scope} variant="muted">
                    {scope}
                  </Tag>
                ))}
              </Flex>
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
      <Text size="sm" variant="muted">
        {t(
          'Revoking deletes the app’s tokens for this account and any approvals it hasn’t exchanged yet. Anyone who can manage the account can revoke.'
        )}
      </Text>
    </Stack>
  );
}
