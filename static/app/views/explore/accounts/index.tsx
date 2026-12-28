import {parseAsString, parseAsStringLiteral, useQueryStates} from 'nuqs';

import {FeatureBadge} from '@sentry/scraps/badge';
import {LinkButton} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Pagination} from '@sentry/scraps/pagination';
import {Text} from '@sentry/scraps/text';

import {Feature} from 'sentry/components/acl/feature';
import {AnalyticsArea} from 'sentry/components/analyticsArea';
import * as Layout from 'sentry/components/layouts/thirds';
import {NoAccess} from 'sentry/components/noAccess';
import {NoProjectMessage} from 'sentry/components/noProjectMessage';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {Placeholder} from 'sentry/components/placeholder';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {formatAbbreviatedNumber} from 'sentry/utils/formatters';
import {getPaginationProps} from 'sentry/utils/pagination';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {
  SESSIONS_FEATURE,
  SESSIONS_MAX_PICKABLE_DAYS,
} from 'sentry/views/explore/sessions';
import {SessionsSearchBar} from 'sentry/views/explore/sessions/sessionsSearchBar';
import {UsersPageFilters} from 'sentry/views/explore/users/common';
import {TopBar} from 'sentry/views/navigation/topBar';

import {AccountPage} from './accountPage';
import {AccountsTable, percent} from './accountsTable';
import {
  ACCOUNT_KEY_OPTIONS,
  ACCOUNT_SORT_LABELS,
  ACCOUNT_SORTS,
  DEFAULT_ACCOUNT_KEY,
  makeAccountAlertTarget,
  useAccounts,
  useAccountTotals,
} from './api';

export const ACCOUNTS_TITLE = t('Accounts');

/**
 * Account and tenant health: the customer accounts sessions belong to, ranked
 * by how much trouble they're having, and one account's health.
 * - `/explore/accounts/`: every account;
 * - `/explore/accounts/:account/`: one account, its users and sessions.
 */
export default function AccountsIndex() {
  const organization = useOrganization();
  const {account} = useParams<{account?: string}>();
  return (
    <SentryDocumentTitle title={ACCOUNTS_TITLE} orgSlug={organization.slug}>
      <AnalyticsArea name="explore.accounts">
        <Feature
          features={[SESSIONS_FEATURE]}
          organization={organization}
          renderDisabled={NoAccess}
        >
          <Stack flex={1}>
            <NoProjectMessage organization={organization}>
              <PageFiltersContainer
                maxPickableDays={SESSIONS_MAX_PICKABLE_DAYS}
                skipLoadLastUsed={!!account}
              >
                {account ? <AccountPage account={account} /> : <AccountsLanding />}
              </PageFiltersContainer>
            </NoProjectMessage>
          </Stack>
        </Feature>
      </AnalyticsArea>
    </SentryDocumentTitle>
  );
}

function AccountsLanding() {
  return (
    <Layout.Body>
      <TopBar.Slot
        name="breadcrumbs"
        title={{
          type: 'page-title',
          label: ACCOUNTS_TITLE,
          trailingActions: {type: 'badge', element: <FeatureBadge type="alpha" />},
        }}
      />
      <Layout.Main width="full">
        <AccountsList />
      </Layout.Main>
    </Layout.Body>
  );
}

function StatCard({
  label,
  value,
  isPending,
  variant,
}: {
  isPending: boolean;
  label: string;
  value: React.ReactNode;
  variant?: 'danger' | 'warning';
}) {
  return (
    <Container padding="md lg" radius="md" borderColor="primary" background="primary">
      <Stack gap="xs">
        <Text size="sm" variant="muted" bold>
          {label}
        </Text>
        {isPending ? (
          <Placeholder height="28px" width="80px" />
        ) : (
          <Text size="xl" bold tabular variant={variant}>
            {value}
          </Text>
        )}
      </Stack>
    </Container>
  );
}

function AccountsList() {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const [{key, query, sort, cursor}, setParams] = useQueryStates({
    key: parseAsString.withDefault(DEFAULT_ACCOUNT_KEY),
    query: parseAsString.withDefault(''),
    sort: parseAsStringLiteral(ACCOUNT_SORTS).withDefault('trouble'),
    cursor: parseAsString,
  });
  const accounts = useAccounts({
    accountKey: key,
    query,
    sort,
    cursor: cursor ?? undefined,
  });
  const totals = useAccountTotals({accountKey: key, query});
  const keyOptions = Array.from(new Set([...ACCOUNT_KEY_OPTIONS, key]), value => ({
    value,
    label: value,
  }));
  const project = selection.projects.length === 1 ? selection.projects[0] : undefined;

  return (
    <Stack gap="lg">
      <Flex gap="md" wrap="wrap" align="center">
        <UsersPageFilters />
        <CompactSelect
          trigger={triggerProps => (
            <OverlayTrigger.Button {...triggerProps} prefix={t('Account')} />
          )}
          value={key}
          options={keyOptions}
          onChange={option => setParams({key: option.value, cursor: null})}
        />
        <Flex flex={1} minWidth="320px">
          <SessionsSearchBar
            initialQuery={query}
            searchSource="accounts"
            placeholder={t('Narrow the sessions: release, plan, os.name, flags…')}
            onSearch={newQuery => setParams({query: newQuery || null, cursor: null})}
          />
        </Flex>
        <LinkButton
          size="sm"
          to={makeAccountAlertTarget(organization.slug, key, project)}
          disabled={!project}
          tooltipProps={{
            title: project
              ? t(
                  'Open an issue for each account that is much less healthy than its own week before.'
                )
              : t('Select one project to alert on its accounts.'),
          }}
        >
          {t('Alert when an account degrades')}
        </LinkButton>
      </Flex>

      <Grid columns={{xs: '1fr 1fr', md: 'repeat(5, 1fr)'}} gap="md">
        <StatCard
          label={t('Accounts')}
          value={formatAbbreviatedNumber(totals.data?.accounts ?? 0)}
          isPending={totals.isPending}
        />
        <StatCard
          label={t('Healthy sessions, all accounts')}
          value={percent(totals.data?.healthyRate ?? null)}
          isPending={totals.isPending}
        />
        <StatCard
          label={t('Degraded vs. last week')}
          value={totals.data?.degraded ?? 0}
          variant={totals.data?.degraded ? 'danger' : undefined}
          isPending={totals.isPending}
        />
        <StatCard
          label={t('Struggling vs. the rest')}
          value={totals.data?.struggling ?? 0}
          variant={totals.data?.struggling ? 'warning' : undefined}
          isPending={totals.isPending}
        />
        <StatCard
          label={t('Users')}
          value={formatAbbreviatedNumber(totals.data?.users ?? 0)}
          isPending={totals.isPending}
        />
      </Grid>

      <Flex justify="end">
        <CompactSelect
          trigger={triggerProps => (
            <OverlayTrigger.Button {...triggerProps} prefix={t('Sort')} size="sm" />
          )}
          value={sort}
          options={ACCOUNT_SORTS.map(value => ({
            value,
            label: ACCOUNT_SORT_LABELS[value],
          }))}
          onChange={option => setParams({sort: option.value, cursor: null})}
        />
      </Flex>

      <AccountsTable
        accountKey={key}
        accounts={accounts.data?.json ?? []}
        isPending={accounts.isPending}
        error={accounts.error}
      />
      <Pagination
        {...getPaginationProps(accounts.data?.headers.Link)}
        onCursor={newCursor => setParams({cursor: newCursor ?? null})}
      />
    </Stack>
  );
}
