import {Fragment, useState} from 'react';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconFire} from '@sentry/icons/fire';
import {IconInfo} from '@sentry/icons/info';
import {IconNot} from '@sentry/icons/not';
import {IconSeer} from '@sentry/icons/seer';
import {IconTimer} from '@sentry/icons/timer';
import {IconWarning} from '@sentry/icons/warning';
import {useQuery} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {Tag} from '@sentry/scraps/badge';
import {DateTime} from '@sentry/scraps/dateTime';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {SegmentedControl} from '@sentry/scraps/segmentedControl';
import {Tabs} from '@sentry/scraps/tabs';
import {Text} from '@sentry/scraps/text';

import {BarChart} from 'sentry/components/charts/barChart';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  changeLabel,
  comparison,
  seriesName,
} from 'sentry/views/investigations/anomaly/format';
import {getAnomaliesPath} from 'sentry/views/investigations/anomaly/paths';
import type {Anomaly} from 'sentry/views/investigations/anomaly/types';
import {TopBar} from 'sentry/views/navigation/topBar';

import type {AnomalyEvent, AnomalyStatus} from './types';

type Period = '24h' | '7d' | '90d';

const HOUR = 3600_000;
const DAY = 24 * HOUR;
const PERIOD_MS: Record<Period, number> = {'24h': DAY, '7d': 7 * DAY, '90d': 30 * DAY};

const URGENCY_LABEL = {high: t('High'), medium: t('Medium'), low: t('Low')} as const;
const URGENCY_ICON = {
  high: <IconFire size="xs" />,
  medium: <IconWarning size="xs" />,
  low: <IconInfo size="xs" />,
} as const;
const URGENCY_VARIANT = {high: 'danger', medium: 'warning', low: 'muted'} as const;

const REASON_LABEL: Record<string, string> = {
  routine: t('Not unusual for this series'),
  low_evidence: t('Too few independent signals'),
};

function useEvents(status: AnomalyStatus, period: Period) {
  const {slug} = useOrganization();
  return useQuery({
    ...apiOptions.as<AnomalyEvent[]>()(
      '/organizations/$organizationIdOrSlug/anomaly-detection/events/',
      {
        path: {organizationIdOrSlug: slug},
        query: {status, statsPeriod: period, per_page: 100},
        staleTime: 30_000,
      }
    ),
    select: selectJsonWithHeaders,
    refetchInterval: 60_000,
  });
}

export default function AnomaliesPage() {
  const {slug} = useOrganization();
  const [period, setPeriod] = useState<Period>('7d');
  const [tab, setTab] = useState<AnomalyStatus>('open');
  const open = useEvents('open', period);
  const resolved = useEvents('resolved', period);
  const ruledOut = useEvents('ruled_out', period);
  const queries = [open, resolved, ruledOut];

  const rows = {
    open: open.data?.json ?? [],
    resolved: resolved.data?.json ?? [],
    ruled_out: ruledOut.data?.json ?? [],
  };
  const hits = (query: typeof open, fallback: number) =>
    Number(query.data?.headers['X-Hits'] ?? fallback);
  const counts = {
    open: hits(open, rows.open.length),
    resolved: hits(resolved, rows.resolved.length),
    ruled_out: hits(ruledOut, rows.ruled_out.length),
  };

  const stats = [
    {label: t('Real'), value: counts.open + counts.resolved},
    {label: t('Ongoing'), value: counts.open},
    {label: t('Resolved'), value: counts.resolved},
    {label: t('Ruled out'), value: counts.ruled_out},
  ];

  return (
    <SentryDocumentTitle title={t('Anomalies')} orgSlug={slug}>
      <TopBar.Slot
        name="breadcrumbs"
        title={{type: 'page-title', label: t('Anomalies')}}
      />
      <Stack flex={1} background="primary" padding="2xl" gap="xl">
        <Flex justify="end">
          <SegmentedControl
            size="xs"
            aria-label={t('Period')}
            value={period}
            onChange={setPeriod}
          >
            <SegmentedControl.Item key="24h">{'24h'}</SegmentedControl.Item>
            <SegmentedControl.Item key="7d">{'7d'}</SegmentedControl.Item>
            <SegmentedControl.Item key="90d">{t('All')}</SegmentedControl.Item>
          </SegmentedControl>
        </Flex>
        {queries.some(q => q.isPending) ? (
          <LoadingIndicator />
        ) : queries.some(q => q.error) ? (
          <LoadingError
            message={t('Could not load anomalies.')}
            onRetry={() => queries.forEach(q => q.refetch())}
          />
        ) : (
          <Fragment>
            <Grid columns="repeat(4, minmax(0, 1fr))" gap="md">
              {stats.map(stat => (
                <Container
                  key={stat.label}
                  borderColor="primary"
                  background="primary"
                  radius="md"
                  padding="lg xl"
                >
                  <Stack>
                    <Text size="2xl" bold>
                      {stat.value}
                    </Text>
                    <Text size="sm" bold>
                      {stat.label}
                    </Text>
                  </Stack>
                </Container>
              ))}
            </Grid>
            <Trend period={period} rows={rows} />
            <Tabs
              aria-label={t('Anomalies')}
              value={tab}
              onChange={key => setTab(key as AnomalyStatus)}
            >
              {({TabList, TabPanels}) => (
                <Fragment>
                  <TabList>
                    <TabList.Item key="open">{`${t('Ongoing')} ${counts.open}`}</TabList.Item>
                    <TabList.Item key="resolved">{`${t('Resolved')} ${counts.resolved}`}</TabList.Item>
                    <TabList.Item key="ruled_out">{`${t('Ruled out')} ${counts.ruled_out}`}</TabList.Item>
                  </TabList>
                  <TabPanels>
                    <TabPanels.Item key="open">
                      <EventList rows={rows.open} empty={t('No ongoing anomalies.')} />
                    </TabPanels.Item>
                    <TabPanels.Item key="resolved">
                      <EventList
                        groupByDay
                        rows={rows.resolved}
                        empty={t('No resolved anomalies in this period.')}
                      />
                    </TabPanels.Item>
                    <TabPanels.Item key="ruled_out">
                      <EventList
                        groupByDay
                        rows={rows.ruled_out}
                        empty={t('Nothing ruled out in this period.')}
                        note={t(
                          'The detector flagged these, but the evaluator rejected them, so no investigation was started.'
                        )}
                      />
                    </TabPanels.Item>
                  </TabPanels>
                </Fragment>
              )}
            </Tabs>
          </Fragment>
        )}
      </Stack>
    </SentryDocumentTitle>
  );
}

function Trend({
  period,
  rows,
}: {
  period: Period;
  rows: Record<AnomalyStatus, AnomalyEvent[]>;
}) {
  const step = period === '24h' ? HOUR : DAY;
  const buckets = Math.min(PERIOD_MS[period] / step, 30);
  const [now] = useState(() => Date.now());
  const end = Math.ceil(now / step) * step;
  const names = Array.from({length: buckets}, (_, i) => {
    const start = end - (buckets - i) * step;
    return period === '24h'
      ? new Date(start).toLocaleTimeString([], {hour: 'numeric'})
      : new Date(start).toLocaleDateString([], {month: 'short', day: 'numeric'});
  });
  const series = (label: string, events: AnomalyEvent[]) => ({
    seriesName: label,
    data: names.map((name, i) => {
      const from = end - (buckets - i) * step;
      return {
        name,
        value: events.filter(e => {
          const at = Date.parse(e.startedAt);
          return at >= from && at < from + step;
        }).length,
      };
    }),
  });

  return (
    <Container borderColor="primary" background="primary" radius="md" padding="lg xl">
      <Stack gap="md">
        <Text bold size="sm" variant="muted">
          {t('Anomalies detected')}
        </Text>
        <BarChart
          stacked
          height={160}
          colors={theme => {
            // Categorical orange and green are the softer chart hues.
            const palette = theme.tokens.dataviz.categorical[6] ?? [];
            return [
              palette[4] ?? '',
              palette[6] ?? '',
              theme.tokens.graphics.neutral.muted + '66',
            ];
          }}
          grid={{left: 8, right: 8, top: 24, bottom: 8}}
          legend={{show: true, top: 0}}
          xAxis={{type: 'category'}}
          yAxis={{minInterval: 1}}
          series={[
            series(t('Real, ongoing'), rows.open),
            series(t('Real, resolved'), rows.resolved),
            series(t('Ruled out'), rows.ruled_out),
          ]}
        />
      </Stack>
    </Container>
  );
}

function EventList({
  rows,
  empty,
  note,
  groupByDay,
}: {
  empty: string;
  rows: AnomalyEvent[];
  groupByDay?: boolean;
  note?: string;
}) {
  if (!rows.length) {
    return (
      <Stack padding="3xl" align="center">
        <Text variant="muted">{empty}</Text>
      </Stack>
    );
  }
  const groups = new Map<string, AnomalyEvent[]>();
  for (const event of rows) {
    const day = groupByDay ? new Date(event.startedAt).toDateString() : '';
    groups.set(day, [...(groups.get(day) ?? []), event]);
  }
  return (
    <Stack gap="md" paddingTop="lg">
      {note ? (
        <Alert.Container>
          <Alert variant="muted">{note}</Alert>
        </Alert.Container>
      ) : null}
      {Array.from(groups.entries(), ([day, events]) => (
        <Stack key={day} gap="md">
          {day ? (
            <Text bold size="sm" variant="muted">
              {day}
            </Text>
          ) : null}
          {events.map(event => (
            <EventCard key={event.id} event={event} />
          ))}
        </Stack>
      ))}
    </Stack>
  );
}

function describe(event: AnomalyEvent) {
  const evidence = {
    signal: event.signal,
    metric: event.metric,
    dimensionValue: event.dimensionValue,
    changeType: event.changeType,
    actual: event.actual,
    expected: event.expected,
  };
  const values = comparison(evidence as Anomaly['evidence']);
  return [
    `${seriesName(evidence)}: ${changeLabel(evidence)}${values ? ` (${values})` : ''}`,
    event.environment,
  ]
    .filter(Boolean)
    .join(' · ');
}

function EventCard({event}: {event: AnomalyEvent}) {
  const {slug} = useOrganization();
  const ruledOut = event.status === 'ruled_out';
  const target = event.dimensionValue ? ` · ${event.dimensionValue}` : '';
  return (
    <Container borderColor="primary" background="primary" radius="md" padding="lg xl">
      <Flex justify="between" align="start" gap="xl">
        <Stack gap="sm" minWidth={0}>
          <Flex align="center" gap="md" wrap="wrap">
            {event.urgency ? (
              <Tag
                variant={URGENCY_VARIANT[event.urgency]}
                icon={URGENCY_ICON[event.urgency]}
              >
                {URGENCY_LABEL[event.urgency]}
              </Tag>
            ) : null}
            {ruledOut ? (
              <Tag variant="muted" icon={<IconNot size="xs" />}>
                {t('Ruled out')}
              </Tag>
            ) : event.status === 'open' ? (
              <Tag variant="promotion" icon={<IconTimer size="xs" />}>
                {t('Ongoing')}
              </Tag>
            ) : (
              <Tag variant="success" icon={<IconCheckmark size="xs" />}>
                {t('Resolved')}
              </Tag>
            )}
          </Flex>
          <Link to={`${getAnomaliesPath(slug)}${event.id}/`}>
            <Text size="lg" bold>
              {`${event.title}${target}`}
            </Text>
          </Link>
          <Text size="sm" variant="muted" wordBreak="break-word">
            {describe(event)}
          </Text>
        </Stack>
        <Stack gap="sm" align="end" flexShrink={0}>
          <Text size="sm" variant="muted">
            <DateTime date={event.startedAt} />
          </Text>
          {ruledOut && event.reason ? (
            <Text size="sm" variant="muted">
              {REASON_LABEL[event.reason]}
            </Text>
          ) : event.investigationId ? (
            <Tag variant="muted" icon={<IconSeer size="xs" />}>
              {event.investigationId}
            </Tag>
          ) : (
            <Text size="sm" variant="muted">
              {t('No investigation')}
            </Text>
          )}
        </Stack>
      </Flex>
    </Container>
  );
}
