import {useQueries, useQuery, type UseQueryResult} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {Stack} from '@sentry/scraps/layout';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useProjectFromId} from 'sentry/utils/useProjectFromId';
import {InvestigationAccess} from 'sentry/views/investigations/detail/investigationAccess';
import {TopBar} from 'sentry/views/navigation/topBar';

import {AnomalyDetails} from './anomalyDetails';
import {evaluationOptions, replayRetry} from './evaluation';
import {AnomalyIssues} from './issues';
import {getAnomaliesPath} from './paths';
import type {Anomaly, EpisodeOpen, Evaluation, Series} from './types';

// The replay includes every open in the project, not the correlator's members.
// Compare only nearby onsets in this environment. Each replay rescans the project.
export function nearbyChanges(replay: Evaluation, onset: string): EpisodeOpen[] {
  const root = replay.series;
  const time = Date.parse(onset);
  const seriesKey = ({signal, metric, dimensionValue}: Series) =>
    `${signal}:${metric}:${dimensionValue}`;
  const seen = new Set([seriesKey(root)]);
  const changes: EpisodeOpen[] = [];
  for (const open of replay.opens) {
    if (
      open.series.environment !== root.environment ||
      Math.abs(Date.parse(open.startedAt) - time) > 5 * 60_000
    ) {
      continue;
    }
    const key = seriesKey(open.series);
    if (!seen.has(key)) {
      seen.add(key);
      changes.push(open);
    }
  }
  return changes;
}

function AnomalyPage({anomaly}: {anomaly: Anomaly}) {
  const {slug} = useOrganization();
  const project = useProjectFromId({project_id: anomaly.projectId});
  const {detectedAt, environment, evidence} = anomaly;
  const {metric, signal, dimensionValue, startedAt} = evidence;
  // New issues are point events, not measured series.
  const series =
    signal && signal !== 'new_issue' && metric
      ? {signal, metric, environment, dimensionValue: dimensionValue ?? ''}
      : null;
  const replay = useQuery(evaluationOptions(slug, anomaly, series));
  const nearby =
    replay.data && detectedAt ? nearbyChanges(replay.data, startedAt ?? detectedAt) : [];
  // Preload two comparisons. Other services replay only while selected in the mesh.
  const comparisons = nearby.slice(0, 2);
  const results = useQueries({
    queries: comparisons.map(open => evaluationOptions(slug, anomaly, open.series)),
  });
  const title = t('Anomaly #%s', anomaly.investigationId ?? anomaly.eventId);

  return (
    <SentryDocumentTitle title={title} orgSlug={slug}>
      <TopBar.Slot
        name="breadcrumbs"
        title={{type: 'page-title', label: title}}
        items={[
          {type: 'link', label: t('Explore'), to: getAnomaliesPath(slug)},
          {type: 'link', label: t('Anomalies'), to: getAnomaliesPath(slug)},
        ]}
      />
      <AnomalyDetails
        anomaly={anomaly}
        project={project}
        series={series}
        refreshFailed={replay.isRefetchError}
        evaluation={replay.data}
        loading={replay.isLoading}
        retry={replayRetry(replay)}
        additionalOpens={nearby.slice(comparisons.length)}
        nearby={comparisons.map((open, i) => ({
          open,
          evaluation: results[i]?.data,
          loading: results[i]?.isLoading ?? false,
          refreshFailed: results[i]?.isRefetchError,
          retry: results[i] && replayRetry(results[i]),
        }))}
        issues={<AnomalyIssues anomaly={anomaly} />}
      />
    </SentryDocumentTitle>
  );
}

type AnomalyResult = Pick<
  UseQueryResult<Anomaly>,
  'data' | 'error' | 'isPending' | 'refetch'
>;

export function AnomalyContent({data, isPending, error, refetch}: AnomalyResult) {
  if (isPending) {
    return <LoadingIndicator />;
  }
  if (error instanceof RequestError && (error.status === 403 || error.status === 404)) {
    return (
      <Stack padding="2xl">
        <Alert.Container>
          <Alert variant="warning">
            {t('This anomaly is unavailable or you don’t have access to it.')}
          </Alert>
        </Alert.Container>
      </Stack>
    );
  }
  if (!data) {
    return <LoadingError message={t('Could not load the anomaly.')} onRetry={refetch} />;
  }
  return (
    <Stack flex={1} background="primary">
      {error && (
        <Alert.Container>
          <Alert variant="warning">
            {t('Could not refresh the anomaly. Showing the last known status.')}
          </Alert>
        </Alert.Container>
      )}
      <AnomalyPage anomaly={data} />
    </Stack>
  );
}

function AnomalyLoader() {
  const {investigationId} = useParams<{investigationId: string}>();
  const {slug} = useOrganization();
  const result = useQuery({
    ...apiOptions.as<Anomaly>()(
      '/organizations/$organizationIdOrSlug/anomaly-detection/anomaly/',
      {path: {organizationIdOrSlug: slug}, query: {investigationId}, staleTime: 30_000}
    ),
    refetchInterval: query => (query.state.data?.json.isOpen ? 60_000 : false),
  });
  return <AnomalyContent {...result} />;
}

export default function AnomalyView() {
  return (
    <InvestigationAccess>
      <AnomalyLoader />
    </InvestigationAccess>
  );
}
