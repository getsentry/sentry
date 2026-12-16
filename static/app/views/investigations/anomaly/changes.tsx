import {Fragment, useState} from 'react';
import {useQuery} from '@tanstack/react-query';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {DateTime} from '@sentry/scraps/dateTime';
import {Disclosure} from '@sentry/scraps/disclosure';
import {InfoTip} from '@sentry/scraps/info';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {LazyRender} from 'sentry/components/lazyRender';
import {LoadingError} from 'sentry/components/loadingError';
import {Placeholder} from 'sentry/components/placeholder';
import {Timeline} from 'sentry/components/timeline';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import {evaluationOptions, replayRetry} from './evaluation';
import {seriesName} from './format';
import {AffectedUsers} from './issues';
import {ChartLegend, LiveChart, ReplayChart} from './replayChart';
import {ServiceMesh, type OutboundCall} from './serviceMesh';
import type {Anomaly, EpisodeOpen, Evaluation, Series} from './types';

export type Change = {
  detectedAt: string | null;
  dimension: string | null;
  evaluation: Evaluation | undefined;
  label: string;
  loading: boolean;
  name: string;
  signal: string | null;
  refreshFailed?: boolean;
  retry?: () => void;
};

export function Spread({
  anomaly,
  changes,
  service,
  additionalOpens = [],
}: {
  anomaly: Anomaly;
  changes: Change[];
  service: string;
  additionalOpens?: EpisodeOpen[];
}) {
  // Only outbound spans establish a call. Multiple metrics can flag the same dependency.
  const calls = new Map<string, OutboundCall>();
  function addCall(
    signal: string | null,
    dimension: string | null,
    label: string,
    origin: boolean,
    chart: React.ReactNode
  ) {
    if (!dimension || (signal !== 'outbound_http' && signal !== 'outbound_db')) {
      return;
    }
    const key = `${signal}:${dimension}`;
    if (!calls.has(key)) {
      calls.set(key, {dimension, label, origin, chart});
    }
  }
  for (const change of changes) {
    addCall(
      change.signal,
      change.dimension,
      change.label,
      change === changes[0],
      <Chart change={change} standalone />
    );
  }
  for (const open of additionalOpens) {
    const {series} = open;
    addCall(
      series.signal,
      series.dimensionValue,
      series.metric === 'p95' ? t('Latency increased') : t('Failure rate increased'),
      false,
      <SelectedReplay anomaly={anomaly} open={open} />
    );
  }
  return (
    <ServiceMesh
      anomaly={anomaly}
      calls={calls}
      rootChart={
        anomaly.evidence.signal === 'new_issue' ? (
          <AffectedUsers anomaly={anomaly} />
        ) : (
          changes[0] && <Chart change={changes[0]} standalone />
        )
      }
    >
      {calls.size > 0 && (
        <Stack gap="lg">
          <Heading as="h3" size="md">
            {t('Outbound dependencies')}
          </Heading>
          <Grid
            columns={{
              zero: 'minmax(0, 1fr) 32px minmax(0, 1.25fr)',
              sm: 'minmax(0, 1fr) minmax(32px, 0.8fr) minmax(0, 1fr)',
            }}
            align="center"
          >
            <Stack
              gap="2xs"
              borderColor="primary"
              radius="md"
              background="secondary"
              padding="sm md"
              minWidth={0}
              row="1"
            >
              <Text bold size="sm" wordBreak="break-word">
                {service}
              </Text>
              <Text variant="muted" size="xs">
                {t('Outbound calls')}
              </Text>
            </Stack>
            {Array.from(calls, ([key, {dimension, label, origin}], index) => {
              return (
                <Fragment key={key}>
                  <Grid
                    column="2"
                    row={String(index + 1)}
                    columns="1fr 1fr"
                    alignSelf="stretch"
                    rows="1fr 1fr"
                  >
                    {index === 0 && (
                      <Container row="2" column="1" borderTopColor="primary" />
                    )}
                    <Container
                      row="1"
                      column="2"
                      borderLeftColor={index > 0 ? 'primary' : 'none'}
                      borderBottomColor="primary"
                    />
                    {index < calls.size - 1 && (
                      <Container row="2" column="2" borderLeftColor="primary" />
                    )}
                  </Grid>
                  <Container column="3" row={String(index + 1)} padding="sm 0">
                    <Flex
                      align="center"
                      justify="between"
                      wrap="wrap"
                      gap="xs"
                      radius="md"
                      padding="sm md"
                      borderColor={origin ? 'warning.vibrant' : 'primary'}
                      background={origin ? 'transparent.warning.muted' : 'secondary'}
                    >
                      <Stack minWidth={0} gap="2xs">
                        <Text bold size="sm" wordBreak="break-word">
                          {dimension}
                        </Text>
                        <Text size="xs" variant="muted">
                          {label}
                        </Text>
                      </Stack>
                      <Tag variant={origin ? 'warning' : 'muted'}>
                        {origin ? t('Trigger') : t('Concurrent')}
                      </Tag>
                    </Flex>
                  </Container>
                </Fragment>
              );
            })}
          </Grid>
          <Flex align="center" gap="sm">
            <Container width="16px" borderTopColor="primary" />
            <Text size="sm" variant="muted">
              {t('Calls')}
            </Text>
          </Flex>
        </Stack>
      )}
    </ServiceMesh>
  );
}

function SelectedReplay({anomaly, open}: {anomaly: Anomaly; open: EpisodeOpen}) {
  const {slug} = useOrganization();
  // Query the original project's outbound metric on the shared replay window.
  // The marker belongs to this episode, not necessarily the first detection.
  const replay = useQuery(evaluationOptions(slug, anomaly, open.series));
  return (
    <Chart
      standalone
      change={{
        detectedAt: open.timestamp,
        evaluation: replay.data,
        loading: replay.isLoading,
        refreshFailed: replay.isRefetchError,
        retry: replayRetry(replay),
      }}
    />
  );
}

function Chart({
  change,
  standalone,
}: {
  change: Pick<
    Change,
    'detectedAt' | 'evaluation' | 'loading' | 'refreshFailed' | 'retry'
  >;
  standalone?: boolean;
}) {
  if (change.loading) {
    return <Placeholder height="150px" />;
  }
  if (change.retry && !change.evaluation) {
    return (
      <LoadingError message={t('Could not load the replay.')} onRetry={change.retry} />
    );
  }
  if (
    !change.detectedAt ||
    !change.evaluation?.minutes.some(point => point.actual !== null)
  ) {
    return (
      <Text variant="muted">{t('No measurements available for this time range.')}</Text>
    );
  }
  return (
    <Fragment>
      {change.refreshFailed && (
        <Flex align="center" gap="sm" wrap="wrap">
          <Text size="sm" variant="warning">
            {t('Could not refresh the replay. Showing the last available data.')}
          </Text>
          {change.retry && (
            <Button size="xs" onClick={change.retry}>
              {t('Retry')}
            </Button>
          )}
        </Flex>
      )}
      {standalone && (
        <Flex align="center" gap="sm" wrap="wrap">
          <Text size="sm" bold wordBreak="break-word">
            {seriesName(change.evaluation.series)}
            {change.evaluation.series.metric === 'p95' && t(' · p95 latency')}
          </Text>
          <Text size="sm" variant="muted">
            <DateTime date={change.evaluation.displayStart} /> –{' '}
            <DateTime date={change.evaluation.displayEnd} />
          </Text>
        </Flex>
      )}
      <ReplayChart evaluation={change.evaluation} detectedAt={change.detectedAt} />
      {standalone && (
        <ChartLegend
          hasEpisode={change.evaluation.minutes.some(point => point.episodeOpen)}
        />
      )}
    </Fragment>
  );
}

export function Changes({
  changes,
  projectId,
  series,
}: {
  changes: Change[];
  projectId: string;
  series: Series | null;
}) {
  const [showLive, setShowLive] = useState(false);
  const replay = changes[0]?.evaluation;
  return (
    <Stack gap="lg">
      <Flex align="center" gap="sm" wrap="wrap">
        <Heading as="h3" size="md">
          {t('What changed')}
        </Heading>
        <InfoTip
          title={t(
            'Replays use current data and may differ from the original detection. Other metrics changed around the same time, but may have unrelated causes.'
          )}
        />
        {replay && (
          <Text size="sm" variant="muted">
            {t('Replay window')} · <DateTime date={replay.displayStart} /> –{' '}
            <DateTime date={replay.displayEnd} />
          </Text>
        )}
        {series && (
          <Button
            size="xs"
            aria-expanded={showLive}
            onClick={() => setShowLive(!showLive)}
          >
            {showLive ? t('Hide live chart') : t('View live')}
          </Button>
        )}
      </Flex>
      {series && showLive && <LiveChart projectId={projectId} series={series} />}
      {replay && Date.parse(replay.replayedTo) < Date.parse(replay.displayEnd) && (
        <Text size="sm" variant="muted">
          {t('Replayed up to')} <DateTime date={replay.replayedTo} />
        </Text>
      )}
      <Grid
        columns={{zero: 'minmax(0, 1fr)', sm: 'repeat(2, minmax(0, 1fr))'}}
        gap="2xl lg"
      >
        {changes.map(change => (
          <Stack
            key={`${change.signal}:${change.name}:${change.detectedAt}`}
            gap="md"
            minWidth={0}
          >
            <Text bold size="sm" wordBreak="break-word">
              {change.name} ·{' '}
              {change.evaluation?.series.metric === 'p95' && t('p95 latency · ')}
              {change.label}
            </Text>
            <Chart change={change} />
          </Stack>
        ))}
      </Grid>
      {changes.some(change =>
        change.evaluation?.minutes.some(point => point.actual !== null)
      ) && (
        <ChartLegend
          hasEpisode={changes.some(change =>
            change.evaluation?.minutes.some(point => point.episodeOpen)
          )}
        />
      )}
      {changes[0]?.evaluation?.shapesAvailable === false && (
        <Text variant="muted" size="sm">
          {t('Seasonal data was unavailable for this replay.')}
        </Text>
      )}
    </Stack>
  );
}

function ChangeDetails({
  change,
  query,
  root,
}: {
  change: Change;
  query: Anomaly['seriesQuery'];
  root: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  return (
    <Disclosure size="xs" minWidth={0} expanded={expanded} onExpandedChange={setExpanded}>
      <Disclosure.Title>
        <Text variant="accent" size="sm">
          {root && query && change.evaluation ? t('Chart & query') : t('Details')}
        </Text>
      </Disclosure.Title>
      <Disclosure.Content>
        {expanded && (
          <Stack gap="md" minWidth={0}>
            {change.evaluation && (
              <LazyRender containerHeight={150} withoutContainer>
                <Chart change={change} />
              </LazyRender>
            )}
            {query && (
              <Timeline.Data>
                <Text monospace wrap="pre-wrap" wordBreak="break-word">
                  {JSON.stringify(query, null, 2)}
                </Text>
              </Timeline.Data>
            )}
          </Stack>
        )}
      </Disclosure.Content>
    </Disclosure>
  );
}

export function InvestigationTimeline({
  changes,
  anomaly,
  service,
}: {
  anomaly: Anomaly;
  changes: Change[];
  service: string;
}) {
  return (
    <Stack gap="lg">
      <Heading as="h2" size="xl">
        {t('Detection timeline')}
      </Heading>
      <Timeline.Container>
        {changes
          .toSorted(
            (a, b) => Date.parse(a.detectedAt ?? '') - Date.parse(b.detectedAt ?? '')
          )
          .map(change => {
            const root = change === changes[0];
            const query = root ? anomaly.seriesQuery : change.evaluation?.series;
            return (
              <Timeline.Item
                key={`${change.signal}:${change.name}:${change.detectedAt}`}
                title={
                  <Text bold wordBreak="break-word">
                    {root
                      ? t('Anomaly detected: %s', change.name)
                      : t('%s changed in the replay', change.name)}
                  </Text>
                }
                timestamp={
                  change.detectedAt && <DateTime date={change.detectedAt} mode="time" />
                }
                icon={<Timeline.Dot />}
              >
                <Stack gap="xs">
                  <Text wordBreak="break-word">
                    {service} · {change.label}
                  </Text>
                  {(query || change.evaluation) && (
                    <ChangeDetails change={change} query={query} root={root} />
                  )}
                </Stack>
              </Timeline.Item>
            );
          })}
      </Timeline.Container>
    </Stack>
  );
}
