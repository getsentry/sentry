import {Fragment, useState} from 'react';
import {useQuery} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {DateTime} from '@sentry/scraps/dateTime';
import {Disclosure} from '@sentry/scraps/disclosure';
import {InfoTip} from '@sentry/scraps/info';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';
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
import {ChartLegend, ReplayChart} from './replayChart';
import {ServiceMesh, type OutboundCall} from './serviceMesh';
import type {Anomaly, EpisodeOpen, Evaluation} from './types';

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

function changeKey(change: Change) {
  return `${change.signal}:${change.name}:${change.detectedAt}`;
}

type Card = {content: React.ReactNode; key: string; title?: string};

export function MeshChanges({
  anomaly,
  changes,
  additionalOpens = [],
}: {
  anomaly: Anomaly;
  changes: Change[];
  additionalOpens?: EpisodeOpen[];
}) {
  const [extra, setExtra] = useState<Card[]>([]);
  const [hidden, setHidden] = useState<ReadonlySet<string>>(new Set());
  // Only outbound spans establish a call. Multiple metrics can flag the same dependency.
  const calls = new Map<string, OutboundCall>();
  function addCall(
    signal: string | null,
    dimension: string | null,
    label: string,
    origin: boolean,
    chart: React.ReactNode,
    cardKey?: string
  ) {
    if (!dimension || (signal !== 'outbound_http' && signal !== 'outbound_db')) {
      return;
    }
    const key = `${signal}:${dimension}`;
    if (!calls.has(key)) {
      calls.set(key, {dimension, label, origin, chart, cardKey});
    }
  }
  for (const change of changes) {
    addCall(
      change.signal,
      change.dimension,
      change.label,
      change === changes[0],
      <Chart change={change} standalone />,
      changeKey(change)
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
  const isNewIssue = anomaly.evidence.signal === 'new_issue';
  const defaults: Card[] = isNewIssue
    ? [{key: 'root', content: <AffectedUsers anomaly={anomaly} />}]
    : changes.map(change => ({
        key: changeKey(change),
        title: `${change.name} · ${
          change.evaluation?.series.metric === 'p95' ? t('p95 latency · ') : ''
        }${change.label}`,
        content: <Chart change={change} />,
      }));
  const cards = [...defaults.filter(card => !hidden.has(card.key)), ...extra];
  const replay = changes[0]?.evaluation;

  function select(
    node: {id: string; name: string},
    call: OutboundCall | undefined,
    isRoot: boolean
  ) {
    const defaultKey = call?.cardKey ?? (isRoot && isNewIssue ? 'root' : undefined);
    if (defaultKey) {
      setHidden(current => {
        const next = new Set(current);
        if (!next.delete(defaultKey)) {
          next.add(defaultKey);
        }
        return next;
      });
      return;
    }
    if (isRoot) {
      return;
    }
    setExtra(current =>
      current.some(card => card.key === node.id)
        ? current.filter(card => card.key !== node.id)
        : [
            ...current,
            {
              key: node.id,
              title: call ? undefined : node.name,
              content: call ? (
                call.chart
              ) : (
                <Text size="sm" variant="muted">
                  {t('No matching anomaly data for this service in the replay window.')}
                </Text>
              ),
            },
          ]
    );
  }

  return (
    <Stack gap="xl" minWidth={0}>
      <ServiceMesh
        key={anomaly.investigationId ?? anomaly.eventId}
        anomaly={anomaly}
        calls={calls}
        isShown={(node, call) =>
          call?.cardKey
            ? !hidden.has(call.cardKey)
            : extra.some(card => card.key === node.id)
        }
        onSelect={select}
      />
      <Stack gap="lg">
        <Flex align="center" gap="sm" wrap="wrap">
          <Heading as="h3" size="md">
            {t('Affected metrics')}
          </Heading>
          <InfoTip
            title={t(
              'Replays use current data and may differ from the original detection. Click a service in the mesh to add its chart.'
            )}
          />
        </Flex>
        {replay && Date.parse(replay.replayedTo) < Date.parse(replay.displayEnd) && (
          <Text size="sm" variant="muted">
            {t('Replayed up to')} <DateTime date={replay.replayedTo} />
          </Text>
        )}
        <Grid
          columns={{zero: 'minmax(0, 1fr)', sm: 'repeat(2, minmax(0, 1fr))'}}
          gap="2xl lg"
        >
          {cards.map(card => (
            <Stack key={card.key} gap="md" minWidth={0}>
              {card.title && (
                <Text bold size="sm" wordBreak="break-word">
                  {card.title}
                </Text>
              )}
              {card.content}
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
    </Stack>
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
