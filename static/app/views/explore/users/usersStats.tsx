import {useTheme} from '@emotion/react';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {InfoText} from '@sentry/scraps/info';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {MiniBarChart} from 'sentry/components/charts/miniBarChart';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {Placeholder} from 'sentry/components/placeholder';
import {t, tct} from 'sentry/locale';
import {formatAbbreviatedNumber} from 'sentry/utils/formatters';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';
import type {TimeSeries} from 'sentry/views/dashboards/widgets/common/types';
import {Line} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/line';
import {TimeSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/timeSeriesWidget/timeSeriesWidgetVisualization';
import {Widget} from 'sentry/views/dashboards/widgets/widget/widget';

import type {UserSeriesPoint, UserStats} from './usersApi';

const SPARKLINE_TOOLTIP = {appendToBody: true};

interface StatCardProps {
  label: string;
  value: React.ReactNode;
  children?: React.ReactNode;
  description?: string;
  isPending?: boolean;
}

function StatCard({label, value, description, children, isPending}: StatCardProps) {
  return (
    <Container
      padding="md lg"
      radius="md"
      borderColor="primary"
      background="primary"
      minWidth="0"
    >
      <Stack gap="xs">
        {description ? (
          <InfoText title={description} size="sm" bold>
            {label}
          </InfoText>
        ) : (
          <Text size="sm" variant="muted" bold>
            {label}
          </Text>
        )}
        {isPending ? (
          <Placeholder height="28px" width="80px" />
        ) : (
          <Text size="xl" bold tabular>
            {value}
          </Text>
        )}
        {isPending ? null : children}
      </Stack>
    </Container>
  );
}

function share(part: number, whole: number) {
  return whole > 0 ? formatPercentage(part / whole, 1) : '—';
}

/**
 * The page's headline numbers: users in range, active now, new and returning,
 * affected by errors, crashed.
 */
export function UsersStatCards({
  stats,
  isPending,
}: {
  isPending: boolean;
  stats: UserStats | undefined;
}) {
  const theme = useTheme();
  const users = stats?.users ?? 0;
  return (
    <Grid
      columns={{zero: 'repeat(2, minmax(0, 1fr))', md: 'repeat(5, minmax(0, 1fr))'}}
      gap="md"
      data-test-id="users-stats"
    >
      <StatCard
        label={t('Users')}
        description={t('Unique users with a session in this range.')}
        value={formatAbbreviatedNumber(users)}
        isPending={isPending}
      />
      <StatCard
        label={t('Active now')}
        description={t(
          'Users with a session update in the last 5 minutes, whatever the date range. Refreshes every 30 seconds.'
        )}
        value={
          <Flex as="span" align="center" gap="sm">
            {formatAbbreviatedNumber(stats?.activeNow ?? 0)}
            {(stats?.activeNow ?? 0) > 0 && <Tag variant="success">{t('Live')}</Tag>}
          </Flex>
        }
        isPending={isPending}
      >
        {stats && stats.activeSeries.length > 0 && (
          <MiniBarChart
            height={24}
            isGroupedByDate
            showTimeInTooltip
            hideDelay={50}
            tooltip={SPARKLINE_TOOLTIP}
            colors={[theme.tokens.dataviz.semantic.accent]}
            series={[
              {
                seriesName: t('Active users'),
                data: stats.activeSeries.map(point => ({
                  name: point.timestamp * 1000,
                  value: point.users,
                })),
              },
            ]}
          />
        )}
      </StatCard>
      <StatCard
        label={t('New / Returning')}
        description={t(
          'New users had no session in the same length of time before this range; returning users did.'
        )}
        value={tct('[new] / [returning]', {
          new: formatAbbreviatedNumber(stats?.newUsers ?? 0),
          returning: formatAbbreviatedNumber(stats?.returningUsers ?? 0),
        })}
        isPending={isPending}
      >
        <Text size="sm" variant="muted">
          {t('%s new', share(stats?.newUsers ?? 0, users))}
        </Text>
      </StatCard>
      <StatCard
        label={t('Affected by errors')}
        description={t(
          'Users with at least one unhealthy session: errored, crashed, abnormal, unhandled or with an error counted.'
        )}
        value={formatAbbreviatedNumber(stats?.affectedUsers ?? 0)}
        isPending={isPending}
      >
        <Text size="sm" variant={(stats?.affectedUsers ?? 0) > 0 ? 'warning' : 'muted'}>
          {t('%s of users', share(stats?.affectedUsers ?? 0, users))}
        </Text>
      </StatCard>
      <StatCard
        label={t('Crashed')}
        description={t('Users with at least one crashed session.')}
        value={formatAbbreviatedNumber(stats?.crashedUsers ?? 0)}
        isPending={isPending}
      >
        <Text size="sm" variant={(stats?.crashedUsers ?? 0) > 0 ? 'danger' : 'muted'}>
          {t(
            '%s crash-free',
            users > 0 ? formatPercentage(1 - (stats?.crashedUsers ?? 0) / users) : '—'
          )}
        </Text>
      </StatCard>
    </Grid>
  );
}

function toTimeSeries(
  points: UserSeriesPoint[],
  interval: number,
  field: keyof Omit<UserSeriesPoint, 'timestamp'>,
  yAxis: string
): TimeSeries {
  return {
    yAxis,
    meta: {interval: interval * 1000, valueType: 'integer', valueUnit: null},
    values: points.map(point => ({
      timestamp: point.timestamp * 1000,
      value: point[field],
    })),
  };
}

/**
 * Unique users over time, with how many of them had an unhealthy or crashed
 * session. Used for all users and for one user's sessions.
 */
export function UsersOverTimeChart({
  points,
  interval,
  isPending,
  error,
  title,
  labels,
}: {
  error: Error | null;
  interval: number;
  isPending: boolean;
  labels: {affected: string; crashed: string; users: string};
  points: UserSeriesPoint[];
  title: string;
}) {
  const {selection} = usePageFilters();
  const plottables = [
    new Line(toTimeSeries(points, interval, 'users', labels.users), {
      alias: labels.users,
    }),
    new Line(toTimeSeries(points, interval, 'affected', labels.affected), {
      alias: labels.affected,
    }),
    new Line(toTimeSeries(points, interval, 'crashed', labels.crashed), {
      alias: labels.crashed,
    }),
  ];

  let visualization: React.ReactNode;
  if (isPending) {
    visualization = <TimeSeriesWidgetVisualization.LoadingPlaceholder />;
  } else if (error) {
    visualization = <Widget.WidgetError error={error} />;
  } else if (points.length === 0) {
    visualization = <TimeSeriesWidgetVisualization.NoData />;
  } else {
    visualization = (
      <TimeSeriesWidgetVisualization
        pageFilters={selection}
        plottables={plottables}
        showLegend="always"
      />
    );
  }

  // The panel takes its row's height and the chart fills what the title leaves,
  // so a taller neighbour (the adoption table) leaves no empty space below it.
  return (
    <Stack
      gap="md"
      padding="lg"
      radius="md"
      borderColor="primary"
      background="primary"
      minWidth="0"
      height="100%"
      data-test-id="users-chart"
    >
      <Text bold>{title}</Text>
      <Container position="relative" flexGrow={1} minHeight="220px">
        <Container position="absolute" inset={0}>
          {visualization}
        </Container>
      </Container>
    </Stack>
  );
}

/**
 * Each release's users, their share of everyone and how healthy they were. A
 * release narrows the page to it.
 */
export function ReleaseAdoptionTable({
  stats,
  isPending,
  onSelectRelease,
}: {
  isPending: boolean;
  onSelectRelease: (release: string) => void;
  stats: UserStats | undefined;
}) {
  const releases = stats?.releases ?? [];
  return (
    <Container
      padding="lg"
      radius="md"
      borderColor="primary"
      background="primary"
      minWidth="0"
      height="100%"
      data-test-id="release-adoption-panel"
    >
      <Stack gap="md">
        <Text bold>{t('Adoption by release')}</Text>
        <Table
          density="compressed"
          columns={[
            {key: 'release', width: 'minmax(120px, 2fr)'},
            {key: 'users', width: 'minmax(80px, 1fr)'},
            {key: 'crashFree', width: '90px'},
          ]}
          data-test-id="release-adoption"
          header={
            <Table.HeaderRow>
              <Table.HeaderCell>{t('Release')}</Table.HeaderCell>
              <Table.HeaderCell>{t('Users')}</Table.HeaderCell>
              <Table.HeaderCell>{t('Crash-free')}</Table.HeaderCell>
            </Table.HeaderRow>
          }
        >
          {isPending ? (
            <Table.Loading />
          ) : releases.length === 0 ? (
            <Table.Empty>
              <Text variant="muted">{t('No releases in this range.')}</Text>
            </Table.Empty>
          ) : (
            releases.map(release => (
              <Table.Row key={release.release}>
                <Table.RowCell>
                  <Button
                    size="zero"
                    variant="link"
                    onClick={() => onSelectRelease(release.release)}
                    aria-label={t('Show users of %s', release.release)}
                  >
                    <Text ellipsis>{release.release}</Text>
                  </Button>
                </Table.RowCell>
                <Table.RowCell>
                  <Stack gap="2xs" width="100%">
                    <Text tabular size="sm">
                      {tct('[users] · [share]', {
                        users: formatAbbreviatedNumber(release.users),
                        share: formatPercentage(release.share, 0),
                      })}
                    </Text>
                    <ShareBar share={release.share} />
                  </Stack>
                </Table.RowCell>
                <Table.RowCell>
                  <Text
                    tabular
                    size="sm"
                    variant={
                      release.crashFreeUsers !== null && release.crashFreeUsers < 0.99
                        ? 'danger'
                        : 'success'
                    }
                  >
                    {release.crashFreeUsers === null
                      ? '—'
                      : formatPercentage(release.crashFreeUsers, 1)}
                  </Text>
                </Table.RowCell>
              </Table.Row>
            ))
          )}
        </Table>
      </Stack>
    </Container>
  );
}

function ShareBar({share: value}: {share: number}) {
  return (
    <Container
      height="4px"
      width="100%"
      radius="xs"
      background="secondary"
      overflow="hidden"
    >
      <Container
        height="100%"
        background="tertiary"
        style={{width: `${Math.round(Math.min(Math.max(value, 0), 1) * 100)}%`}}
        data-test-id="release-share"
      >
        <ShareFill />
      </Container>
    </Container>
  );
}

function ShareFill() {
  const theme = useTheme();
  return (
    <div
      style={{
        height: '100%',
        width: '100%',
        background: theme.tokens.dataviz.semantic.accent,
      }}
    />
  );
}
