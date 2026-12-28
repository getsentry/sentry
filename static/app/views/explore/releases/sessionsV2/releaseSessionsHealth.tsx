import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';

import {LinkButton} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {GroupList} from 'sentry/components/issues/groupList';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Placeholder} from 'sentry/components/placeholder';
import {TableNoDataPanel} from 'sentry/components/tables/tableNoDataPanel';
import {t, tct} from 'sentry/locale';
import {TraceItemDataset} from 'sentry/types/traceItem';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {formatAbbreviatedNumber} from 'sentry/utils/formatters';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {TimeSeries} from 'sentry/views/dashboards/widgets/common/types';
import {Line} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/line';
import {TimeSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/timeSeriesWidget/timeSeriesWidgetVisualization';
import {Widget} from 'sentry/views/dashboards/widgets/widget/widget';
import {useTraceItemDatasetAttributes} from 'sentry/views/explore/hooks/useTraceItemAttributes';
import {SESSIONS_REFERRER} from 'sentry/views/explore/sessions/api';

import {
  findReleaseHealth,
  useReleaseAdoptionV2,
  useReleasesHealthV2,
  type AdoptionPoint,
  type ReleaseHealthNumbers,
} from './api';
import {
  formatRate,
  getReleaseSessionIssuesTarget,
  getReleaseSessionsTarget,
  getReleaseUsersTarget,
  RateDelta,
  RateWithDelta,
  SESSION_REGRESSION_ISSUE_TYPE,
} from './common';

type ReleaseParams = {
  end?: string | null;
  environment?: string[];
  start?: string | null;
  statsPeriod?: string | null;
  utc?: string | null;
};

/**
 * Attributes worth breaking a release's health down by; any other session
 * attribute is in the picker too.
 */
const BREAKDOWN_KEYS = [
  'os.name',
  'browser.name',
  'user.geo.country_code',
  'device.family',
  'mcp.client.name',
  'plan',
  'session.lifecycle',
  'sdk.name',
];

const BREAKDOWN_FIELDS = [
  'count_unique(session.id)',
  'count_unique(user.id)',
  'healthy_rate()',
  'crash_free_rate()',
  'healthy_user_rate()',
];

const HIDDEN_BREAKDOWN_KEYS = new Set([
  'release',
  'project',
  'projectId',
  'session.id',
  'session.status',
  'trace',
  'id',
]);

interface ReleaseSessionsHealthProps {
  params: ReleaseParams;
  projectId: number;
  version: string;
}

/**
 * The release's health from Sessions v2's per-session rows: rates against the
 * previous release, health markers and classifiers, a breakdown by any session
 * attribute, adoption over time, and the detector's session-health issues.
 */
export function ReleaseSessionsHealth({
  version,
  projectId,
  params,
}: ReleaseSessionsHealthProps) {
  const organization = useOrganization();
  const scope = {...params, project: [projectId]};
  const health = useReleasesHealthV2({releases: [version], params: scope});
  const row = findReleaseHealth(health.data, version, projectId);

  return (
    <Stack gap="lg" marginTop="xl" marginBottom="2xl" data-test-id="release-sessions-v2">
      <Flex justify="between" align="center" wrap="wrap" gap="md">
        <Text size="lg" bold>
          {t('Session health')}
        </Text>
        <Flex gap="sm" wrap="wrap">
          <LinkButton
            size="xs"
            to={getReleaseSessionsTarget(organization.slug, version, {projectId})}
          >
            {t('Open in Sessions')}
          </LinkButton>
          <LinkButton
            size="xs"
            to={getReleaseUsersTarget(organization.slug, version, projectId)}
          >
            {t('Open in Users')}
          </LinkButton>
        </Flex>
      </Flex>
      {health.isPending ? (
        <Placeholder height="96px" />
      ) : health.error ? (
        <Text variant="danger">{t('Could not load the session health.')}</Text>
      ) : row ? (
        <ReleaseHealthCards current={row} previous={row.previous} />
      ) : (
        <Text variant="muted">{t('No sessions in this release for the period.')}</Text>
      )}
      {row && (row.markers.length > 0 || row.classifiers.length > 0) && (
        <MarkersAndClassifiers
          current={row}
          previous={row.previous}
          version={version}
          projectId={projectId}
        />
      )}
      <AdoptionChart version={version} params={scope} />
      <HealthBreakdown version={version} projectId={projectId} params={params} />
      <SessionIssues version={version} projectId={projectId} params={params} />
    </Stack>
  );
}

function StatCard({
  label,
  value,
  children,
}: {
  label: string;
  value: React.ReactNode;
  children?: React.ReactNode;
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
        {children}
      </Stack>
    </Container>
  );
}

function ReleaseHealthCards({
  current,
  previous,
}: {
  current: ReleaseHealthNumbers;
  previous: ReleaseHealthNumbers | null;
}) {
  const rates = [
    {label: t('Healthy sessions'), field: 'healthyRate'},
    {label: t('Crash-free sessions'), field: 'crashFreeRate'},
    {label: t('Healthy users'), field: 'healthyUserRate'},
    {label: t('Crash-free users'), field: 'crashFreeUserRate'},
  ] as const;
  return (
    <Stack gap="sm">
      <Grid columns={{zero: '1fr 1fr', md: 'repeat(5, 1fr)'}} gap="md">
        <StatCard label={t('Sessions')} value={formatAbbreviatedNumber(current.sessions)}>
          <Text size="xs" variant="muted">
            {tct('[users] users', {users: formatAbbreviatedNumber(current.users)})}
          </Text>
        </StatCard>
        {rates.map(({label, field}) => (
          <StatCard key={field} label={label} value={formatRate(current[field])}>
            <RateDelta
              current={current[field]}
              previous={previous?.[field]}
              previousRelease={previous?.release}
              higherIsBetter
            />
          </StatCard>
        ))}
      </Grid>
      <Text size="xs" variant="muted">
        {previous
          ? tct('Compared with the previous release, [release], over the same period.', {
              release: <strong>{previous.release}</strong>,
            })
          : t('No previous release with sessions in this period to compare with.')}
      </Text>
    </Stack>
  );
}

function MarkersAndClassifiers({
  current,
  previous,
  version,
  projectId,
}: {
  current: ReleaseHealthNumbers;
  previous: ReleaseHealthNumbers | null;
  projectId: number;
  version: string;
}) {
  const organization = useOrganization();
  const previousMarkers = new Map(previous?.markers.map(m => [m.id, m.rate]));
  const previousClassifiers = new Map(
    previous?.classifiers.map(c => [c.attribute, c.rate])
  );
  return (
    <Grid columns={{zero: '1fr', lg: '1fr 1fr'}} gap="lg">
      <Container padding="lg" radius="md" borderColor="primary" background="primary">
        <Stack gap="md">
          <Text bold>{t('Health markers')}</Text>
          <Table
            density="compressed"
            columns={[
              {key: 'name', width: 'minmax(140px, 2fr)'},
              {key: 'rate', width: 'minmax(140px, 1fr)'},
            ]}
            data-test-id="release-health-markers"
          >
            <Table.HeaderRow>
              <Table.HeaderCell>{t('Marker')}</Table.HeaderCell>
              <Table.HeaderCell>{t('Sessions')}</Table.HeaderCell>
            </Table.HeaderRow>
            {current.markers.map(marker => (
              <Table.Row key={marker.id}>
                <Table.RowCell>
                  <Link
                    to={{
                      ...getReleaseSessionsTarget(organization.slug, version, {
                        projectId,
                      }),
                      query: {
                        ...getReleaseSessionsTarget(organization.slug, version, {
                          projectId,
                        }).query,
                        marker: marker.id,
                      },
                    }}
                  >
                    {marker.name}
                  </Link>
                </Table.RowCell>
                <Table.RowCell>
                  <RateWithDelta
                    current={marker.rate}
                    previous={previousMarkers.get(marker.id)}
                    previousRelease={previous?.release}
                    higherIsBetter={false}
                  />
                </Table.RowCell>
              </Table.Row>
            ))}
          </Table>
        </Stack>
      </Container>
      <Container padding="lg" radius="md" borderColor="primary" background="primary">
        <Stack gap="md">
          <Text bold>{t('Classifiers')}</Text>
          {current.classifiers.length === 0 ? (
            <Text variant="muted" size="sm">
              {t('No conversation classifiers are enabled for this project.')}
            </Text>
          ) : (
            <Table
              density="compressed"
              columns={[
                {key: 'name', width: 'minmax(140px, 2fr)'},
                {key: 'rate', width: 'minmax(140px, 1fr)'},
                {key: 'sessions', width: 'minmax(80px, 1fr)'},
              ]}
              data-test-id="release-classifiers"
            >
              <Table.HeaderRow>
                <Table.HeaderCell>{t('Classifier')}</Table.HeaderCell>
                <Table.HeaderCell>{t('Matched')}</Table.HeaderCell>
                <Table.HeaderCell>{t('Looked at')}</Table.HeaderCell>
              </Table.HeaderRow>
              {current.classifiers.map(classifier => (
                <Table.Row key={classifier.attribute}>
                  <Table.RowCell>{classifier.name}</Table.RowCell>
                  <Table.RowCell>
                    <RateWithDelta
                      current={classifier.rate}
                      previous={previousClassifiers.get(classifier.attribute)}
                      previousRelease={previous?.release}
                      higherIsBetter={false}
                    />
                  </Table.RowCell>
                  <Table.RowCell>
                    <Text tabular>{classifier.sessions.toLocaleString()}</Text>
                  </Table.RowCell>
                </Table.Row>
              ))}
            </Table>
          )}
        </Stack>
      </Container>
    </Grid>
  );
}

function toTimeSeries(
  points: AdoptionPoint[],
  interval: number,
  field: 'sessions' | 'users' | 'adoption',
  yAxis: string
): TimeSeries {
  return {
    yAxis,
    meta: {
      interval: interval * 1000,
      valueType: field === 'adoption' ? 'percentage' : 'integer',
      valueUnit: null,
    },
    values: points.map(point => ({
      timestamp: point.timestamp * 1000,
      value: point[field],
    })),
  };
}

function AdoptionChart({
  version,
  params,
}: {
  params: ReleaseParams & {project: number[]};
  version: string;
}) {
  const [show, setShow] = useState<'adoption' | 'activity'>('activity');
  const {data, isPending, error} = useReleaseAdoptionV2({release: version, params});
  const points = data?.series ?? [];
  const interval = data?.interval ?? 3600;
  const plottables =
    show === 'adoption'
      ? [
          new Line(toTimeSeries(points, interval, 'adoption', t('Adoption')), {
            alias: t('Share of sessions'),
          }),
        ]
      : [
          new Line(toTimeSeries(points, interval, 'sessions', t('Sessions')), {
            alias: t('Sessions'),
          }),
          new Line(toTimeSeries(points, interval, 'users', t('Active users')), {
            alias: t('Active users'),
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
      <TimeSeriesWidgetVisualization plottables={plottables} showLegend="always" />
    );
  }

  return (
    <Container
      padding="lg"
      radius="md"
      borderColor="primary"
      background="primary"
      minWidth="0"
      data-test-id="release-adoption-v2"
    >
      <Stack gap="md">
        <Flex justify="between" align="center">
          <Text bold>{t('Adoption and active users')}</Text>
          <CompactSelect
            size="xs"
            value={show}
            onChange={option => setShow(option.value)}
            options={[
              {value: 'activity', label: t('Sessions and users')},
              {value: 'adoption', label: t('Share of sessions')},
            ]}
          />
        </Flex>
        <Container position="relative" height="220px">
          {visualization}
        </Container>
      </Stack>
    </Container>
  );
}

function SessionIssues({
  version,
  projectId,
  params,
}: {
  params: ReleaseParams;
  projectId: number;
  version: string;
}) {
  const organization = useOrganization();
  const query = new MutableSearch([`issue.type:${SESSION_REGRESSION_ISSUE_TYPE}`]);
  query.addFilterValue('release', version);
  return (
    <Stack gap="md" minWidth="0" data-test-id="release-session-issues">
      <Flex justify="between" align="center">
        <Text bold>{t('Session health issues')}</Text>
        <LinkButton
          size="xs"
          to={getReleaseSessionIssuesTarget(organization.slug, version, projectId)}
        >
          {t('View in Issues')}
        </LinkButton>
      </Flex>
      <GroupList
        endpoint={{path: '/organizations/$organizationIdOrSlug/issues/'}}
        queryParams={{
          query: query.formatString(),
          project: String(projectId),
          environment: params.environment,
          // The detector evaluates nightly: look back further than the release
          // period, so a release's issues show whichever range is picked.
          statsPeriod: '30d',
          limit: 5,
          sort: 'date',
        }}
        numPlaceholderRows={3}
        withChart={false}
        withColumns={[]}
        withPagination={false}
        canSelectGroups={false}
        renderEmptyMessage={() => (
          <Text variant="muted" size="sm">
            {t('The nightly detector found no session-health regressions here.')}
          </Text>
        )}
        source="release-sessions-v2"
      />
    </Stack>
  );
}

function HealthBreakdown({
  version,
  projectId,
  params,
}: {
  params: ReleaseParams;
  projectId: number;
  version: string;
}) {
  const organization = useOrganization();
  const [groupBy, setGroupBy] = useState(BREAKDOWN_KEYS[0]!);
  const {attributes} = useTraceItemDatasetAttributes(
    TraceItemDataset.SESSIONS,
    {projects: [projectId]},
    'string'
  );
  const keys = Array.from(
    new Set([...BREAKDOWN_KEYS, ...Object.keys(attributes ?? {})])
  ).filter(key => !HIDDEN_BREAKDOWN_KEYS.has(key) && !key.startsWith('sentry.'));

  const search = new MutableSearch('');
  search.addFilterValue('release', version);
  const fields = [groupBy, ...BREAKDOWN_FIELDS];
  const {data, isPending, error} = useQuery({
    ...apiOptions.as<{data: Array<Record<string, string | number | null>>}>()(
      '/organizations/$organizationIdOrSlug/events/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          ...params,
          project: [projectId],
          dataset: DiscoverDatasets.SESSIONS,
          field: fields,
          query: search.formatString(),
          sort: '-count_unique(session.id)',
          per_page: 20,
          referrer: `${SESSIONS_REFERRER}.release-breakdown`,
        },
        staleTime: 60_000,
      }
    ),
  });
  const rows = data?.data ?? [];

  return (
    <Container
      padding="lg"
      radius="md"
      borderColor="primary"
      background="primary"
      minWidth="0"
      data-test-id="release-health-breakdown"
    >
      <Stack gap="md">
        <Flex justify="between" align="center" wrap="wrap" gap="md">
          <Flex gap="md" align="center">
            <Text bold>{t('Health by')}</Text>
            <CompactSelect
              size="xs"
              search
              menuTitle={t('Session attribute')}
              value={groupBy}
              onChange={option => setGroupBy(option.value)}
              options={keys.map(key => ({value: key, label: key}))}
            />
          </Flex>
          <LinkButton
            size="xs"
            to={getReleaseSessionsTarget(organization.slug, version, {
              projectId,
              groupBy,
              table: 'aggregates',
            })}
          >
            {t('Open in Sessions')}
          </LinkButton>
        </Flex>
        {isPending ? (
          <LoadingIndicator />
        ) : error ? (
          <Text variant="danger">{t('Could not load the breakdown.')}</Text>
        ) : (
          <Table
            density="compressed"
            columns={[
              {key: 'group', width: 'minmax(160px, 2fr)'},
              ...BREAKDOWN_FIELDS.map(field => ({
                key: field,
                width: 'minmax(100px, 1fr)',
              })),
            ]}
            data-test-id="release-breakdown-table"
          >
            <Table.HeaderRow>
              <Table.HeaderCell>{groupBy}</Table.HeaderCell>
              <Table.HeaderCell>{t('Sessions')}</Table.HeaderCell>
              <Table.HeaderCell>{t('Users')}</Table.HeaderCell>
              <Table.HeaderCell>{t('Healthy sessions')}</Table.HeaderCell>
              <Table.HeaderCell>{t('Crash-free sessions')}</Table.HeaderCell>
              <Table.HeaderCell>{t('Healthy users')}</Table.HeaderCell>
            </Table.HeaderRow>
            {rows.length === 0 ? (
              <TableNoDataPanel />
            ) : (
              rows.map((row, index) => {
                const value = row[groupBy];
                const label =
                  value === null || value === undefined || value === ''
                    ? t('(none)')
                    : String(value);
                const filter = new MutableSearch('');
                if (value !== null && value !== undefined && value !== '') {
                  filter.addFilterValue(groupBy, String(value));
                } else {
                  filter.addFilterValue('!has', groupBy);
                }
                return (
                  <Table.Row key={`${label}-${index}`}>
                    <Table.RowCell>
                      <Text ellipsis>
                        <Link
                          to={getReleaseSessionsTarget(organization.slug, version, {
                            projectId,
                            extraQuery: filter.formatString(),
                          })}
                        >
                          {label}
                        </Link>
                      </Text>
                    </Table.RowCell>
                    <Table.RowCell>
                      <Text tabular>{formatCount(row['count_unique(session.id)'])}</Text>
                    </Table.RowCell>
                    <Table.RowCell>
                      <Text tabular>{formatCount(row['count_unique(user.id)'])}</Text>
                    </Table.RowCell>
                    <Table.RowCell>
                      <Text tabular>{formatRateCell(row['healthy_rate()'])}</Text>
                    </Table.RowCell>
                    <Table.RowCell>
                      <Text tabular>{formatRateCell(row['crash_free_rate()'])}</Text>
                    </Table.RowCell>
                    <Table.RowCell>
                      <Text tabular>{formatRateCell(row['healthy_user_rate()'])}</Text>
                    </Table.RowCell>
                  </Table.Row>
                );
              })
            )}
          </Table>
        )}
      </Stack>
    </Container>
  );
}

function formatCount(value: string | number | null | undefined) {
  return typeof value === 'number' ? value.toLocaleString() : '—';
}

function formatRateCell(value: string | number | null | undefined) {
  return typeof value === 'number' ? formatRate(value) : '—';
}
