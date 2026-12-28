import {Fragment} from 'react';
import {parseAsString, useQueryStates} from 'nuqs';

import {CompactSelect} from '@sentry/scraps/compactSelect';
import {InfoText} from '@sentry/scraps/info';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import * as Layout from 'sentry/components/layouts/thirds';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {DatePageFilter} from 'sentry/components/pageFilters/date/datePageFilter';
import {EnvironmentPageFilter} from 'sentry/components/pageFilters/environment/environmentPageFilter';
import {PageFilterBar} from 'sentry/components/pageFilters/pageFilterBar';
import {ProjectPageFilter} from 'sentry/components/pageFilters/project/projectPageFilter';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {Placeholder} from 'sentry/components/placeholder';
import {TableNoDataPanel} from 'sentry/components/tables/tableNoDataPanel';
import {t, tct} from 'sentry/locale';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {formatAbbreviatedNumber} from 'sentry/utils/formatters';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';
import {useFetchEventsTimeSeries} from 'sentry/utils/timeSeries/useFetchEventsTimeSeries';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {TimeSeries} from 'sentry/views/dashboards/widgets/common/types';
import {Bars} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/bars';
import {Line} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/line';
import type {Plottable} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';
import {TimeSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/timeSeriesWidget/timeSeriesWidgetVisualization';
import {Widget} from 'sentry/views/dashboards/widgets/widget/widget';

import {SESSIONS_COUNT, USERS_COUNT, useSessionsAggregates} from './api';
import {HEALTHY_RATE} from './sessionsChart';
import {SessionsSearchBar} from './sessionsSearchBar';
import {getSessionsPathname} from './urls';
import {
  useCounterMetrics,
  useMetricAttributeKeys,
  useSessionUsage,
  USAGE_REFERRER,
  type UsagePoint,
  type UsageStats,
} from './usageApi';

const P50_DURATION = 'p50(session.duration)';
const P95_DURATION = 'p95(session.duration)';

/**
 * What "a feature" is in each kind of app: the command a CLI process ran, the
 * MCP client, the route. The first one the sessions carry is the default.
 */
export const FEATURE_ATTRIBUTES = [
  'cli.command',
  'mcp.client.name',
  'session.lifecycle',
  'browser.name',
];

/**
 * Who and where: each is a mix of sessions and users.
 */
export const MIX_ATTRIBUTES = [
  {key: 'release', label: t('Version adoption')},
  {key: 'os.name', label: t('OS')},
  {key: 'cli.shell', label: t('Shell')},
  {key: 'cli.invoked_by', label: t('Human, agent or CI')},
  {key: 'browser.name', label: t('Browser')},
  {key: 'device.family', label: t('Device')},
  {key: 'cli.runtime', label: t('Runtime')},
];

const MIX_TOP = 6;

/**
 * Sessions → Usage: how much the selected projects are used, from the
 * sessions they already send. Active users per day, week and month, new
 * against returning, retention, usage per feature with its success rate and
 * duration, the version, OS and shell mix, and counter metrics (clicks, widget
 * interactions) from the SDK's metrics API, all on one page.
 */
export default function SessionsUsage() {
  const [{query, feature, counter, counterBy}, setParams] = useQueryStates({
    query: parseAsString.withDefault(''),
    feature: parseAsString,
    counter: parseAsString,
    counterBy: parseAsString,
  });
  const usage = useSessionUsage(query);

  return (
    <Layout.Body>
      <Layout.Main width="full">
        <Stack gap="lg">
          <Flex gap="md" wrap="wrap" align="center">
            <PageFilterBar condensed>
              <ProjectPageFilter />
              <EnvironmentPageFilter />
              <DatePageFilter />
            </PageFilterBar>
            <Flex flex={1} minWidth="300px">
              <SessionsSearchBar
                initialQuery={query}
                searchSource="sessions-usage"
                onSearch={newQuery => setParams({query: newQuery || null})}
              />
            </Flex>
          </Flex>
          <UsageStatCards
            stats={usage.data}
            isPending={usage.isPending}
            error={usage.error}
          />
          <Grid columns={{zero: '1fr', lg: '3fr 2fr'}} gap="lg" align="start">
            <ActiveUsersChart
              points={usage.data?.series ?? []}
              isPending={usage.isPending}
              error={usage.error}
            />
            <RetentionTable stats={usage.data} isPending={usage.isPending} />
          </Grid>
          <FeatureUsage
            query={query}
            feature={feature}
            onFeatureChange={value => setParams({feature: value})}
          />
          <Grid
            columns={{zero: '1fr', md: 'repeat(2, minmax(0, 1fr))', xl: 'repeat(3, 1fr)'}}
            gap="lg"
          >
            {MIX_ATTRIBUTES.map(({key, label}) => (
              <MixTable key={key} attribute={key} label={label} query={query} />
            ))}
          </Grid>
          <CounterMetrics
            counter={counter}
            counterBy={counterBy}
            onChange={(next: {counter?: string | null; counterBy?: string | null}) =>
              setParams(next)
            }
          />
        </Stack>
      </Layout.Main>
    </Layout.Body>
  );
}

function Panel({
  title,
  description,
  children,
  testId,
  actions,
}: {
  children: React.ReactNode;
  title: string;
  actions?: React.ReactNode;
  description?: string;
  testId?: string;
}) {
  return (
    <Container
      padding="lg"
      radius="md"
      borderColor="primary"
      background="primary"
      minWidth="0"
      data-test-id={testId}
    >
      <Stack gap="md">
        <Flex gap="md" align="center" justify="between" wrap="wrap">
          {description ? (
            <InfoText title={description} bold>
              {title}
            </InfoText>
          ) : (
            <Text bold>{title}</Text>
          )}
          {actions}
        </Flex>
        {children}
      </Stack>
    </Container>
  );
}

function StatCard({
  label,
  value,
  description,
  detail,
  isPending,
}: {
  description: string;
  isPending: boolean;
  label: string;
  value: React.ReactNode;
  detail?: React.ReactNode;
}) {
  return (
    <Container
      padding="md lg"
      radius="md"
      borderColor="primary"
      background="primary"
      minWidth="0"
    >
      <Stack gap="xs">
        <InfoText title={description} size="sm" bold>
          {label}
        </InfoText>
        {isPending ? (
          <Placeholder height="28px" width="80px" />
        ) : (
          <Text size="xl" bold tabular>
            {value}
          </Text>
        )}
        {!isPending && detail ? (
          <Text size="sm" variant="muted">
            {detail}
          </Text>
        ) : null}
      </Stack>
    </Container>
  );
}

function rate(value: number | null | undefined, places = 0) {
  return typeof value === 'number' ? formatPercentage(value, places) : '—';
}

export function UsageStatCards({
  stats,
  isPending,
  error,
}: {
  error: Error | null;
  isPending: boolean;
  stats: UsageStats | undefined;
}) {
  if (error) {
    return <Text variant="danger">{t('Could not load usage.')}</Text>;
  }
  const totals = stats?.totals;
  const last = stats?.series.at(-1);
  return (
    <Grid
      columns={{zero: 'repeat(2, minmax(0, 1fr))', md: 'repeat(6, minmax(0, 1fr))'}}
      gap="md"
      data-test-id="usage-stats"
    >
      <StatCard
        label={t('Daily active users')}
        description={t('Users with a session in a day, averaged over the days in range.')}
        value={formatAbbreviatedNumber(Math.round(totals?.dailyActiveUsers ?? 0))}
        detail={last ? t('%s in the last 24h', last.activeUsers) : undefined}
        isPending={isPending}
      />
      <StatCard
        label={t('Weekly active users')}
        description={t('Users with a session in the last 7 days of the range.')}
        value={formatAbbreviatedNumber(totals?.weeklyActiveUsers ?? 0)}
        isPending={isPending}
      />
      <StatCard
        label={t('Monthly active users')}
        description={t(
          'Users with a session in the last 30 days of the range, or as far back as sessions are kept.'
        )}
        value={formatAbbreviatedNumber(totals?.monthlyActiveUsers ?? 0)}
        detail={
          totals?.stickiness === null || totals?.stickiness === undefined
            ? undefined
            : t('%s stickiness (DAU/MAU)', rate(totals.stickiness))
        }
        isPending={isPending}
      />
      <StatCard
        label={t('Sessions')}
        description={t(
          'Sessions started in range: one per CLI command, visit, conversation or app launch.'
        )}
        value={formatAbbreviatedNumber(totals?.sessions ?? 0)}
        detail={
          totals && totals.users > 0
            ? t('%s per user', (totals.sessions / totals.users).toFixed(1))
            : undefined
        }
        isPending={isPending}
      />
      <StatCard
        label={t('New / Returning')}
        description={t(
          'New users had their first session in range; returning users had one before it. First sessions are looked for as far back as sessions are kept (30 days).'
        )}
        value={tct('[new] / [returning]', {
          new: formatAbbreviatedNumber(totals?.newUsers ?? 0),
          returning: formatAbbreviatedNumber(totals?.returningUsers ?? 0),
        })}
        detail={
          totals?.newUsersIncomplete
            ? t('Too little history before this range to tell')
            : undefined
        }
        isPending={isPending}
      />
      <StatCard
        label={t('Came back next week')}
        description={t(
          'Of the users active in the week before last, the share who were active again last week.'
        )}
        value={rate(totals?.cameBackNextWeek)}
        detail={
          totals?.cameBackNextWeekBase
            ? t('of %s users', totals.cameBackNextWeekBase)
            : undefined
        }
        isPending={isPending}
      />
    </Grid>
  );
}

function usageSeries(
  points: UsagePoint[],
  field: 'activeUsers' | 'newUsers' | 'returningUsers' | 'weeklyActiveUsers',
  yAxis: string
): TimeSeries {
  return {
    yAxis,
    meta: {interval: 24 * 3600 * 1000, valueType: 'integer', valueUnit: null},
    values: points.map(point => ({
      timestamp: point.timestamp * 1000,
      value: point[field],
    })),
  };
}

export function ActiveUsersChart({
  points,
  isPending,
  error,
}: {
  error: Error | null;
  isPending: boolean;
  points: UsagePoint[];
}) {
  const {selection} = usePageFilters();
  const plottables: Plottable[] = [
    new Bars(usageSeries(points, 'returningUsers', t('Returning users')), {
      alias: t('Returning users'),
      stack: 'users',
    }),
    new Bars(usageSeries(points, 'newUsers', t('New users')), {
      alias: t('New users'),
      stack: 'users',
    }),
    new Line(usageSeries(points, 'weeklyActiveUsers', t('Weekly active users')), {
      alias: t('Weekly active users (rolling 7 days)'),
    }),
  ];
  let visualization: React.ReactNode;
  if (isPending) {
    visualization = <TimeSeriesWidgetVisualization.LoadingPlaceholder />;
  } else if (error) {
    visualization = (
      <Container position="absolute" inset={0}>
        <Widget.WidgetError error={error} />
      </Container>
    );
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
  return (
    <Panel
      title={t('Active users per day')}
      description={t(
        'Each bar is a day: users whose first session was that day (new) and everyone else (returning). The line is the users of the 7 days ending that day.'
      )}
      testId="usage-active-users"
    >
      <Container position="relative" height="260px">
        {visualization}
      </Container>
    </Panel>
  );
}

function weekLabel(seconds: number) {
  return new Date(seconds * 1000).toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
  });
}

/**
 * Weekly cohorts: users by the week of their first session, and the share of
 * them active in each week after.
 */
export function RetentionTable({
  stats,
  isPending,
}: {
  isPending: boolean;
  stats: UsageStats | undefined;
}) {
  const cohorts = stats?.retention ?? [];
  const weeks = Math.max(0, ...cohorts.map(cohort => cohort.retained.length));
  let body: React.ReactNode;
  if (isPending) {
    body = <LoadingIndicator />;
  } else if (cohorts.length === 0) {
    body = (
      <Text variant="muted">
        {t('Retention needs at least two weeks of sessions in range.')}
      </Text>
    );
  } else {
    body = (
      <Table
        columns={[
          {key: 'week', width: 'minmax(90px, 1fr)'},
          {key: 'users', width: 'minmax(60px, 1fr)'},
          ...Array.from({length: weeks}, (_, index) => ({
            key: `w${index + 1}`,
            width: 'minmax(64px, 1fr)',
          })),
        ]}
        data-test-id="usage-retention"
      >
        <Table.HeaderRow>
          <Table.HeaderCell>{t('First seen')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Users')}</Table.HeaderCell>
          {Array.from({length: weeks}, (_, index) => (
            <Table.HeaderCell key={index}>{t('Week %s', index + 1)}</Table.HeaderCell>
          ))}
        </Table.HeaderRow>
        {cohorts.map(cohort => (
          <Table.Row key={cohort.week}>
            <Table.RowCell>
              {cohort.incomplete ? (
                <InfoText
                  title={t(
                    'Sessions are kept 30 days: some of these users may have been seen before.'
                  )}
                >
                  {weekLabel(cohort.week)}
                </InfoText>
              ) : (
                weekLabel(cohort.week)
              )}
            </Table.RowCell>
            <Table.RowCell>{cohort.users.toLocaleString()}</Table.RowCell>
            {Array.from({length: weeks}, (_, index) => (
              <Table.RowCell key={index}>
                {index < cohort.retained.length && cohort.users > 0
                  ? rate(cohort.retained[index])
                  : ''}
              </Table.RowCell>
            ))}
          </Table.Row>
        ))}
      </Table>
    );
  }
  return (
    <Panel
      title={t('Did they come back?')}
      description={t(
        'Users grouped by the week of their first session, and the share of them with a session in each week after.'
      )}
      testId="usage-retention-panel"
    >
      {body}
    </Panel>
  );
}

/**
 * The first feature attribute the selected projects' sessions carry.
 */
function useFeatureAttribute(feature: string | null, query: string) {
  const probe = useSessionsAggregates({
    fields: ['cli.command', 'mcp.client.name', SESSIONS_COUNT],
    query: `${query} (has:cli.command OR has:mcp.client.name)`.trim(),
    perPage: 1,
    enabled: !feature,
  });
  if (feature) {
    return feature;
  }
  const row = probe.data?.data?.[0];
  if (row?.['cli.command']) {
    return 'cli.command';
  }
  if (row?.['mcp.client.name']) {
    return 'mcp.client.name';
  }
  return probe.isPending ? null : 'session.lifecycle';
}

function formatSeconds(value: string | number | null | undefined) {
  if (typeof value !== 'number') {
    return '—';
  }
  return value >= 10 ? `${value.toFixed(0)}s` : `${value.toFixed(1)}s`;
}

/**
 * One row per feature (a CLI command, an MCP client, ...): how often it is
 * used, by how many people, how often it worked and how long it took.
 */
export function FeatureUsage({
  query,
  feature,
  onFeatureChange,
}: {
  feature: string | null;
  onFeatureChange: (value: string) => void;
  query: string;
}) {
  const organization = useOrganization();
  const attribute = useFeatureAttribute(feature, query);
  const fields = attribute
    ? [attribute, SESSIONS_COUNT, USERS_COUNT, HEALTHY_RATE, P50_DURATION, P95_DURATION]
    : [];
  const {data, isPending, error} = useSessionsAggregates({
    fields,
    query,
    sort: `-${SESSIONS_COUNT}`,
    perPage: 15,
    enabled: !!attribute,
  });
  const series = useFetchEventsTimeSeries(
    DiscoverDatasets.SESSIONS,
    {
      yAxis: [SESSIONS_COUNT],
      query,
      groupBy: attribute ? [attribute] : [],
      topEvents: 5,
      sort: {field: SESSIONS_COUNT, kind: 'desc'},
      interval: '1d',
      enabled: !!attribute,
    },
    `${USAGE_REFERRER}.features`
  );
  const {selection} = usePageFilters();
  const rows = data?.data ?? [];
  const total = rows.reduce(
    (sum, row) =>
      sum + (typeof row[SESSIONS_COUNT] === 'number' ? row[SESSIONS_COUNT] : 0),
    0
  );
  const timeSeries = (series.data?.timeSeries ?? []).filter(item => !item.meta.isOther);

  return (
    <Panel
      title={t('Usage per feature')}
      description={t(
        'One row per value of the attribute that names what a session did: for a CLI, the command (one session per command run). Success is the share of sessions that ended healthy; duration is the session’s.'
      )}
      testId="usage-features"
      actions={
        <CompactSelect
          size="xs"
          menuTitle={t('Feature attribute')}
          value={attribute ?? ''}
          options={Array.from(
            new Set([...FEATURE_ATTRIBUTES, ...(attribute ? [attribute] : [])]),
            key => ({value: key, label: key})
          )}
          onChange={option => onFeatureChange(String(option.value))}
        />
      }
    >
      <Container position="relative" height="200px">
        {series.isPending ? (
          <TimeSeriesWidgetVisualization.LoadingPlaceholder />
        ) : timeSeries.length === 0 ? (
          <TimeSeriesWidgetVisualization.NoData />
        ) : (
          <TimeSeriesWidgetVisualization
            pageFilters={selection}
            plottables={timeSeries.map(item => new Bars(item, {stack: 'features'}))}
            showLegend="always"
          />
        )}
      </Container>
      {isPending || !attribute ? (
        <LoadingIndicator />
      ) : error ? (
        <Text variant="danger">{t('Could not load usage per feature.')}</Text>
      ) : (
        <Table
          columns={[
            {key: 'feature', width: 'minmax(180px, 2fr)'},
            {key: 'sessions', width: 'minmax(90px, 1fr)'},
            {key: 'share', width: 'minmax(70px, 1fr)'},
            {key: 'users', width: 'minmax(70px, 1fr)'},
            {key: 'success', width: 'minmax(80px, 1fr)'},
            {key: 'p50', width: 'minmax(80px, 1fr)'},
            {key: 'p95', width: 'minmax(80px, 1fr)'},
          ]}
          scrollable
        >
          <Table.HeaderRow>
            <Table.HeaderCell>{attribute}</Table.HeaderCell>
            <Table.HeaderCell>{t('Sessions')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Share')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Users')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Success')}</Table.HeaderCell>
            <Table.HeaderCell>{t('p50 duration')}</Table.HeaderCell>
            <Table.HeaderCell>{t('p95 duration')}</Table.HeaderCell>
          </Table.HeaderRow>
          {rows.length === 0 ? (
            <TableNoDataPanel />
          ) : (
            rows.map((row, index) => {
              const value = row[attribute];
              const sessions = row[SESSIONS_COUNT];
              const success = row[HEALTHY_RATE];
              const label =
                value === null || value === undefined || value === ''
                  ? t('(none)')
                  : String(value);
              return (
                <Table.Row key={`${label}-${index}`}>
                  <Table.RowCell>
                    {value === null || value === undefined || value === '' ? (
                      <Text variant="muted">{label}</Text>
                    ) : (
                      <Link
                        to={{
                          pathname: getSessionsPathname(organization.slug),
                          query: {
                            query: `${query} ${attribute}:"${label}"`.trim(),
                            groupBy: 'release',
                          },
                        }}
                      >
                        <Text ellipsis>{label}</Text>
                      </Link>
                    )}
                  </Table.RowCell>
                  <Table.RowCell>
                    {typeof sessions === 'number' ? sessions.toLocaleString() : '—'}
                  </Table.RowCell>
                  <Table.RowCell>
                    {typeof sessions === 'number' && total > 0
                      ? rate(sessions / total, 1)
                      : '—'}
                  </Table.RowCell>
                  <Table.RowCell>
                    {typeof row[USERS_COUNT] === 'number'
                      ? row[USERS_COUNT].toLocaleString()
                      : '—'}
                  </Table.RowCell>
                  <Table.RowCell>
                    <Text
                      variant={
                        typeof success === 'number' && success < 0.95
                          ? 'warning'
                          : undefined
                      }
                    >
                      {typeof success === 'number' ? rate(success, 1) : '—'}
                    </Text>
                  </Table.RowCell>
                  <Table.RowCell>{formatSeconds(row[P50_DURATION])}</Table.RowCell>
                  <Table.RowCell>{formatSeconds(row[P95_DURATION])}</Table.RowCell>
                </Table.Row>
              );
            })
          )}
        </Table>
      )}
    </Panel>
  );
}

/**
 * Sessions and users per value of one attribute, its top values and the rest.
 * Hidden when no session in range carries it.
 */
export function MixTable({
  attribute,
  label,
  query,
}: {
  attribute: string;
  label: string;
  query: string;
}) {
  const {data, isPending} = useSessionsAggregates({
    fields: [attribute, SESSIONS_COUNT, USERS_COUNT],
    query: `${query} has:${attribute}`.trim(),
    sort: `-${SESSIONS_COUNT}`,
    perPage: 50,
  });
  const rows = (data?.data ?? []).filter(
    row => row[attribute] !== null && row[attribute] !== ''
  );
  if (isPending) {
    return (
      <Panel title={label}>
        <Placeholder height="120px" />
      </Panel>
    );
  }
  if (rows.length === 0) {
    return null;
  }
  const count = (row: Record<string, unknown>, key: string) =>
    typeof row[key] === 'number' ? row[key] : 0;
  const total = rows.reduce((sum, row) => sum + count(row, SESSIONS_COUNT), 0);
  const top = rows.slice(0, MIX_TOP);
  const rest = rows.slice(MIX_TOP);
  const restSessions = rest.reduce((sum, row) => sum + count(row, SESSIONS_COUNT), 0);
  return (
    <Panel title={label} testId={`usage-mix-${attribute}`}>
      <Table
        columns={[
          {key: 'value', width: 'minmax(100px, 2fr)'},
          {key: 'share', width: 'minmax(60px, 1fr)'},
          {key: 'sessions', width: 'minmax(70px, 1fr)'},
          {key: 'users', width: 'minmax(60px, 1fr)'},
        ]}
      >
        <Table.HeaderRow>
          <Table.HeaderCell>{attribute}</Table.HeaderCell>
          <Table.HeaderCell>{t('Share')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Sessions')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Users')}</Table.HeaderCell>
        </Table.HeaderRow>
        {top.map(row => (
          <Table.Row key={String(row[attribute])}>
            <Table.RowCell>
              <Text ellipsis>{String(row[attribute])}</Text>
            </Table.RowCell>
            <Table.RowCell>
              {total > 0 ? rate(count(row, SESSIONS_COUNT) / total, 1) : '—'}
            </Table.RowCell>
            <Table.RowCell>{count(row, SESSIONS_COUNT).toLocaleString()}</Table.RowCell>
            <Table.RowCell>{count(row, USERS_COUNT).toLocaleString()}</Table.RowCell>
          </Table.Row>
        ))}
        {rest.length > 0 && (
          <Table.Row>
            <Table.RowCell>
              <Text variant="muted">{t('%s others', rest.length)}</Text>
            </Table.RowCell>
            <Table.RowCell>
              {total > 0 ? rate(restSessions / total, 1) : '—'}
            </Table.RowCell>
            <Table.RowCell>{restSessions.toLocaleString()}</Table.RowCell>
            <Table.RowCell />
          </Table.Row>
        )}
      </Table>
    </Panel>
  );
}

/**
 * Counter metrics the app sends with the SDK's metrics API (`ui.click` with an
 * `element` attribute, `ui.widget` with `widget` and `action`): their totals
 * per attribute value, and the sessions and users behind them. Shown only when
 * the selected projects send a counter.
 */
export function CounterMetrics({
  counter,
  counterBy,
  onChange,
}: {
  counter: string | null;
  counterBy: string | null;
  onChange: (next: {counter?: string | null; counterBy?: string | null}) => void;
}) {
  const names = useCounterMetrics({metricName: null, groupBy: null});
  const metricNames = (names.data?.data ?? [])
    .map(row => row['metric.name'])
    .filter((name): name is string => typeof name === 'string' && name !== '');
  const metricName =
    counter && metricNames.includes(counter) ? counter : (metricNames[0] ?? null);
  const attributes = useMetricAttributeKeys(metricName);
  const groupBy =
    counterBy && attributes.keys.includes(counterBy)
      ? counterBy
      : (attributes.keys[0] ?? null);
  const rows = useCounterMetrics({
    metricName,
    groupBy,
    enabled: !!metricName && !attributes.isPending,
  });
  const {selection} = usePageFilters();
  const series = useFetchEventsTimeSeries(
    DiscoverDatasets.TRACEMETRICS,
    {
      yAxis: ['sum(value)'],
      query: metricName ? `metric.type:counter metric.name:${metricName}` : '',
      groupBy: groupBy ? [groupBy] : [],
      topEvents: groupBy ? 5 : undefined,
      sort: {field: 'sum(value)', kind: 'desc'},
      interval: '1d',
      enabled: !!metricName && !attributes.isPending,
    },
    `${USAGE_REFERRER}.counters`
  );

  if (names.isPending) {
    return null;
  }
  if (metricNames.length === 0) {
    return (
      <Panel title={t('Clicks and interactions')} testId="usage-counters">
        <Text variant="muted">
          {tct(
            'Count anything people do with the SDK’s metrics API, and it shows here next to sessions and users: [code].',
            {
              code: (
                <code>
                  Sentry.metrics.count('ui.click', 1, {'{'}attributes: {'{'}element:
                  'add_to_cart'{'}'}
                  {'}'})
                </code>
              ),
            }
          )}
        </Text>
      </Panel>
    );
  }

  const data = rows.data?.data ?? [];
  const key = groupBy ?? 'metric.name';
  const timeSeries = (series.data?.timeSeries ?? []).filter(item => !item.meta.isOther);
  return (
    <Panel
      title={t('Clicks and interactions')}
      description={t(
        'Counter metrics sent with the SDK’s metrics API, summed per attribute value. Each carries the session it was sent in, so sessions and users are counted too.'
      )}
      testId="usage-counters"
      actions={
        <Flex gap="sm">
          <CompactSelect
            size="xs"
            menuTitle={t('Counter')}
            value={metricName ?? ''}
            options={metricNames.map(name => ({value: name, label: name}))}
            onChange={option =>
              onChange({counter: String(option.value), counterBy: null})
            }
          />
          {attributes.keys.length > 0 && (
            <CompactSelect
              size="xs"
              menuTitle={t('By attribute')}
              value={groupBy ?? ''}
              options={attributes.keys.map(name => ({value: name, label: name}))}
              onChange={option => onChange({counterBy: String(option.value)})}
            />
          )}
        </Flex>
      }
    >
      <Grid columns={{zero: '1fr', lg: '3fr 2fr'}} gap="lg" align="start">
        <Container position="relative" height="240px">
          {series.isPending ? (
            <TimeSeriesWidgetVisualization.LoadingPlaceholder />
          ) : timeSeries.length === 0 ? (
            <TimeSeriesWidgetVisualization.NoData />
          ) : (
            <TimeSeriesWidgetVisualization
              pageFilters={selection}
              plottables={timeSeries.map(item => new Line(item))}
              showLegend="always"
            />
          )}
        </Container>
        {rows.isPending ? (
          <LoadingIndicator />
        ) : (
          <Table
            columns={[
              {key: 'value', width: 'minmax(120px, 2fr)'},
              {key: 'count', width: 'minmax(70px, 1fr)'},
              {key: 'sessions', width: 'minmax(70px, 1fr)'},
              {key: 'users', width: 'minmax(60px, 1fr)'},
            ]}
            data-test-id="usage-counters-table"
          >
            <Table.HeaderRow>
              <Table.HeaderCell>{key}</Table.HeaderCell>
              <Table.HeaderCell>{t('Count')}</Table.HeaderCell>
              <Table.HeaderCell>{t('Sessions')}</Table.HeaderCell>
              <Table.HeaderCell>{t('Users')}</Table.HeaderCell>
            </Table.HeaderRow>
            {data.length === 0 ? (
              <TableNoDataPanel />
            ) : (
              data.map((row, index) => (
                <Fragment key={`${String(row[key])}-${index}`}>
                  <Table.Row>
                    <Table.RowCell>
                      <Text ellipsis>
                        {row[key] === null || row[key] === ''
                          ? t('(none)')
                          : String(row[key])}
                      </Text>
                    </Table.RowCell>
                    <Table.RowCell>
                      {formatAbbreviatedNumber(Number(row['sum(value)'] ?? 0))}
                    </Table.RowCell>
                    <Table.RowCell>
                      {formatAbbreviatedNumber(
                        Number(row['count_unique(session.id)'] ?? 0)
                      )}
                    </Table.RowCell>
                    <Table.RowCell>
                      {formatAbbreviatedNumber(Number(row['count_unique(user.id)'] ?? 0))}
                    </Table.RowCell>
                  </Table.Row>
                </Fragment>
              ))
            )}
          </Table>
        )}
      </Grid>
    </Panel>
  );
}
