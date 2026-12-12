import {Fragment} from 'react';
import {IconAdd} from '@sentry/icons/add';
import {useQuery} from '@tanstack/react-query';
import {parseAsString, useQueryState} from 'nuqs';

import {LinkButton} from '@sentry/scraps/button';
import {DateTime} from '@sentry/scraps/dateTime';
import {EmptyState} from '@sentry/scraps/emptyState';
import {Link} from '@sentry/scraps/link';
import {Pagination} from '@sentry/scraps/pagination';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {getPaginationProps} from 'sentry/utils/pagination';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';

import {getNewServiceAccountUrl, getServiceAccountUrl} from './paths';
import {serviceAccountsApiOptions} from './serviceAccountApi';
import {ServiceAccountOwnerKind} from './serviceAccountOwnerKind';
import {PermissionCount} from './serviceAccountPermissionTable';
import {ProjectAccessSummary} from './serviceAccountProjectAccess';
import {NO_WRITE_ACCESS_REASON, useServiceAccountAccess} from './useServiceAccountAccess';

const COLUMNS: TableColumnConfig[] = [
  {key: 'name', width: 'minmax(0, 2fr)'},
  {key: 'owner', width: 'max-content'},
  {key: 'permissions', width: 'max-content'},
  {key: 'projects', width: 'minmax(0, 1fr)'},
  {key: 'created', width: 'max-content'},
];

export default function OrganizationServiceAccounts() {
  const organization = useOrganization();
  const [cursor] = useQueryState('cursor', parseAsString);
  const {data, isPending, isError, refetch} = useQuery({
    ...serviceAccountsApiOptions(organization, {cursor: cursor ?? undefined}),
    select: selectJsonWithHeaders,
  });
  const accounts = data?.json ?? [];

  const {canWrite} = useServiceAccountAccess();

  const newAccountButton = (
    <LinkButton
      variant="primary"
      icon={<IconAdd />}
      to={getNewServiceAccountUrl(organization.slug)}
      disabled={!canWrite}
      tooltipProps={canWrite ? undefined : {title: NO_WRITE_ACCESS_REASON}}
    >
      {t('New Service Account')}
    </LinkButton>
  );

  return (
    <Fragment>
      <SentryDocumentTitle title={t('Service Accounts')} orgSlug={organization.slug} />
      <SettingsPageHeader
        title={t('Service Accounts')}
        action={newAccountButton}
        subtitle={t(
          'Non-human accounts for CI, scripts, agents and integrations. Each one has its own permissions and access tokens, and never acts as the person who created it.'
        )}
      />
      <Table
        columns={COLUMNS}
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>{t('Name')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Owner')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Permissions')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Project access')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Created')}</Table.HeaderCell>
          </Table.HeaderRow>
        }
      >
        {isError && (
          <Table.Error
            message={t('Failed to load service accounts.')}
            onRetry={refetch}
          />
        )}
        {!isError && isPending && <Table.Loading />}
        {!isError && !isPending && accounts.length === 0 && (
          <Table.Empty>
            <EmptyState
              title={t('No service accounts yet')}
              description={t(
                'Create one to give CI, scripts or agents their own credentials instead of a personal token.'
              )}
              action={newAccountButton}
            />
          </Table.Empty>
        )}
        {accounts?.map(account => (
          <Table.Row key={account.id}>
            <Table.RowCell>
              <Link to={getServiceAccountUrl(organization.slug, account.id)}>
                {account.name}
              </Link>
            </Table.RowCell>
            <Table.RowCell>
              <ServiceAccountOwnerKind ownerKind={account.ownerKind} />
            </Table.RowCell>
            <Table.RowCell>
              <PermissionCount scopes={account.scopes} />
            </Table.RowCell>
            <Table.RowCell>
              <ProjectAccessSummary account={account} />
            </Table.RowCell>
            <Table.RowCell>
              <Text>
                <DateTime date={account.dateCreated} mode="date" year="always" />
              </Text>
            </Table.RowCell>
          </Table.Row>
        ))}
      </Table>
      <Pagination {...getPaginationProps(data?.headers.Link)} />
    </Fragment>
  );
}
