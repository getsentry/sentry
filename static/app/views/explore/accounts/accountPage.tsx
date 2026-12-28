import {parseAsString, useQueryState} from 'nuqs';

import {LinkButton} from '@sentry/scraps/button';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import * as Layout from 'sentry/components/layouts/thirds';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t, tn} from 'sentry/locale';
import {formatAbbreviatedNumber} from 'sentry/utils/formatters';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {TimeSeries} from 'sentry/views/dashboards/widgets/common/types';
import {Line} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/line';
import {TimeSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/timeSeriesWidget/timeSeriesWidgetVisualization';
import {getIssuePathname, getSessionsPathname} from 'sentry/views/explore/sessions/urls';
import {UsersPageFilters, getUsersPathname} from 'sentry/views/explore/users/common';
import {useUsers} from 'sentry/views/explore/users/usersApi';
import {UsersTable} from 'sentry/views/explore/users/usersTable';
import {TopBar} from 'sentry/views/navigation/topBar';

import {percent, points, StatusTag} from './accountsTable';
import {
  accountFilter,
  type AccountSeriesPoint,
  DEFAULT_ACCOUNT_KEY,
  getAccountsPathname,
  makeAccountAlertTarget,
  useAccountDetail,
} from './api';

function toTimeSeries(
  series: AccountSeriesPoint[],
  interval: number,
  field: 'healthyRate' | 'allHealthyRate',
  yAxis: string
): TimeSeries {
  return {
    yAxis,
    meta: {interval: interval * 1000, valueType: 'percentage', valueUnit: null},
    values: series.map(point => ({
      timestamp: point.timestamp * 1000,
      value: point[field],
    })),
  };
}

function Card({
  label,
  value,
  detail,
}: {
  label: string;
  value: string;
  detail?: string | null;
}) {
  return (
    <Container padding="md lg" radius="md" borderColor="primary" background="primary">
      <Stack gap="xs">
        <Text size="sm" variant="muted" bold>
          {label}
        </Text>
        <Text size="xl" bold tabular>
          {value}
        </Text>
        {detail ? (
          <Text size="xs" variant="muted" tabular>
            {detail}
          </Text>
        ) : null}
      </Stack>
    </Container>
  );
}

/**
 * One account: how healthy its sessions were over time beside every account's,
 * the issues its errors are in, and its users, most affected first.
 */
export function AccountPage({account}: {account: string}) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const [key] = useQueryState('key', parseAsString.withDefault(DEFAULT_ACCOUNT_KEY));
  const detail = useAccountDetail({accountKey: key, account});
  const filter = accountFilter(key, account);
  const users = useUsers({query: filter, sort: 'affected', cursor: undefined});
  const row = detail.data?.account;
  const project = selection.projects.length === 1 ? selection.projects[0] : undefined;

  return (
    <Layout.Body>
      <TopBar.Slot
        name="breadcrumbs"
        title={{type: 'page-title', label: t('Account %s', row?.name ?? account)}}
      />
      <Layout.Main width="full">
        <Stack gap="lg">
          <Flex gap="md" wrap="wrap" align="center">
            <UsersPageFilters />
            <LinkButton
              size="sm"
              to={{pathname: getAccountsPathname(organization.slug), query: {key}}}
            >
              {t('All accounts')}
            </LinkButton>
            <Flex flex={1} gap="sm" align="center">
              <Text bold size="lg">
                {row?.name ?? account}
              </Text>
              {row ? <StatusTag status={row.status} /> : null}
            </Flex>
            <LinkButton
              size="sm"
              to={{
                pathname: getSessionsPathname(organization.slug),
                query: {query: filter},
              }}
            >
              {t('Open in Sessions')}
            </LinkButton>
            <LinkButton
              size="sm"
              to={{pathname: getUsersPathname(organization.slug), query: {query: filter}}}
            >
              {t('Open in Users')}
            </LinkButton>
            <LinkButton
              size="sm"
              disabled={!project}
              to={makeAccountAlertTarget(organization.slug, key, project)}
            >
              {t('Alert when an account degrades')}
            </LinkButton>
          </Flex>

          {detail.isPending ? (
            <LoadingIndicator />
          ) : detail.error || !row || !detail.data ? (
            <Text variant="muted">{t('No sessions of %s in this range.', account)}</Text>
          ) : (
            <Stack gap="lg">
              <Grid columns={{xs: '1fr 1fr', md: 'repeat(5, 1fr)'}} gap="md">
                <Card
                  label={t('Healthy sessions')}
                  value={percent(row.healthyRate)}
                  detail={t('all accounts %s', percent(row.allHealthyRate))}
                />
                <Card
                  label={t('vs. last week')}
                  value={points(row.change) ?? '—'}
                  detail={
                    row.baselineHealthyRate === null
                      ? t('no sessions last week')
                      : t('was %s', percent(row.baselineHealthyRate))
                  }
                />
                <Card
                  label={t('Sessions')}
                  value={formatAbbreviatedNumber(row.sessions)}
                  detail={t(
                    '%s unhealthy · %s crashed',
                    formatAbbreviatedNumber(row.unhealthy),
                    formatAbbreviatedNumber(row.crashed)
                  )}
                />
                <Card
                  label={t('Users affected')}
                  value={formatAbbreviatedNumber(row.affectedUsers)}
                  detail={tn('of %s user', 'of %s users', row.users)}
                />
                <Card
                  label={t('Errors')}
                  value={formatAbbreviatedNumber(row.errors)}
                  detail={tn('in %s issue', 'in %s issues', row.issues)}
                />
              </Grid>

              <Container
                padding="lg"
                radius="md"
                borderColor="primary"
                background="primary"
              >
                <Stack gap="md">
                  <Text bold>{t('Healthy sessions, this account against all')}</Text>
                  <Container position="relative" height="220px">
                    {detail.data.series.length === 0 ? (
                      <TimeSeriesWidgetVisualization.NoData />
                    ) : (
                      <TimeSeriesWidgetVisualization
                        pageFilters={selection}
                        showLegend="always"
                        plottables={[
                          new Line(
                            toTimeSeries(
                              detail.data.series,
                              detail.data.interval,
                              'healthyRate',
                              row.name ?? account
                            ),
                            {alias: row.name ?? account}
                          ),
                          new Line(
                            toTimeSeries(
                              detail.data.series,
                              detail.data.interval,
                              'allHealthyRate',
                              t('All accounts')
                            ),
                            {alias: t('All accounts')}
                          ),
                        ]}
                      />
                    )}
                  </Container>
                </Stack>
              </Container>

              {row.markers.length > 0 || detail.data.issues.length > 0 ? (
                <Grid
                  columns={{xs: '1fr', md: row.markers.length > 0 ? '1fr 1fr' : '1fr'}}
                  gap="md"
                >
                  {row.markers.length > 0 ? (
                    <Table
                      columns={[
                        {key: 'marker', width: '1fr'},
                        {key: 'n', width: '100px'},
                      ]}
                      density="compressed"
                    >
                      <Table.HeaderRow>
                        <Table.HeaderCell>{t('Health markers tripped')}</Table.HeaderCell>
                        <Table.HeaderCell>{t('Sessions')}</Table.HeaderCell>
                      </Table.HeaderRow>
                      {row.markers.length === 0 ? (
                        <Table.Empty>
                          <Text variant="muted">{t('None')}</Text>
                        </Table.Empty>
                      ) : (
                        row.markers.map(marker => (
                          <Table.Row key={marker.id}>
                            <Table.RowCell>{marker.name}</Table.RowCell>
                            <Table.RowCell>
                              <Text tabular>{marker.sessions}</Text>
                            </Table.RowCell>
                          </Table.Row>
                        ))
                      )}
                    </Table>
                  ) : null}
                  <Table
                    columns={[
                      {key: 'issue', width: '1fr'},
                      {key: 'n', width: '100px'},
                    ]}
                    density="compressed"
                  >
                    <Table.HeaderRow>
                      <Table.HeaderCell>{t('Issues')}</Table.HeaderCell>
                      <Table.HeaderCell>{t('Events')}</Table.HeaderCell>
                    </Table.HeaderRow>
                    {detail.data.issues.length === 0 ? (
                      <Table.Empty>
                        <Text variant="muted">
                          {t('No error events tagged %s:%s', key, account)}
                        </Text>
                      </Table.Empty>
                    ) : (
                      detail.data.issues.map(issue => (
                        <Table.Row key={issue.groupId}>
                          <Table.RowCell>
                            <Link to={getIssuePathname(organization.slug, issue.groupId)}>
                              <Text ellipsis>{issue.title ?? issue.groupId}</Text>
                            </Link>
                          </Table.RowCell>
                          <Table.RowCell>
                            <Text tabular>{issue.events}</Text>
                          </Table.RowCell>
                        </Table.Row>
                      ))
                    )}
                  </Table>
                </Grid>
              ) : null}
            </Stack>
          )}

          <Stack gap="sm">
            <Text bold>{t('Users of this account, most affected first')}</Text>
            <UsersTable
              users={users.data?.json ?? []}
              isPending={users.isPending}
              error={users.error}
              isFiltered
            />
          </Stack>
        </Stack>
      </Layout.Main>
    </Layout.Body>
  );
}
