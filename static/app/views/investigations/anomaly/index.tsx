import {queryOptions, skipToken, useQueries, useQuery} from '@tanstack/react-query';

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
import {getInvestigationsPath} from 'sentry/views/investigations/utils';
import {TopBar} from 'sentry/views/navigation/topBar';

import {AnomalyDetails} from './anomalyDetails';
import {AnomalyIssues} from './issues';
import type {Anomaly, EpisodeOpen, Evaluation, Series} from './types';

function evaluationOptions(
  organizationIdOrSlug: string,
  anomaly: Anomaly,
  series: Series | null
) {
  return queryOptions({
    ...apiOptions.as<Evaluation>()(
      '/organizations/$organizationIdOrSlug/anomaly-detection/series/evaluate/',
      {
        path: series && anomaly.detectedAt ? {organizationIdOrSlug} : skipToken,
        query: {
          ...series,
          projectId: anomaly.projectId,
          detectedAt: anomaly.detectedAt ?? undefined,
          startedAt: anomaly.evidence.startedAt ?? undefined,
        },
        staleTime: 150_000,
      }
    ),
    // Each replay scans the project. Stop refreshing once the fixed window is full.
    refetchInterval: ({state}) => {
      const replay = state.data?.json;
      return !state.error &&
        replay &&
        Date.parse(replay.replayedTo) < Date.parse(replay.displayEnd)
        ? 150_000
        : false;
    },
    retry: false,
  });
}

function replayRetry(result: {error: Error | null; refetch: () => void}) {
  if (
    !result.error ||
    (result.error instanceof RequestError &&
      [400, 403, 404].includes(result.error.status ?? 0))
  ) {
    return;
  }
  return result.refetch;
}

// The replay includes every open in the project, not the correlator's members.
// Compare only nearby onsets in this environment. Each replay rescans the project.
function nearbyChanges(replay: Evaluation, onset: string): EpisodeOpen[] {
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
  // All opens inform the dependency tree. Only comparisons need another project scan.
  const comparisons = nearby.slice(0, 2);
  const results = useQueries({
    queries: comparisons.map(open => evaluationOptions(slug, anomaly, open.series)),
  });
  const title = t('Anomaly #%s', anomaly.investigationId);

  return (
    <SentryDocumentTitle title={title} orgSlug={slug}>
      <TopBar.Slot
        name="breadcrumbs"
        title={{type: 'page-title', label: title}}
        items={[
          {type: 'link', label: t('Investigations'), to: getInvestigationsPath(slug)},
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

function AnomalyLoader() {
  const {investigationId} = useParams<{investigationId: string}>();
  const {slug} = useOrganization();
  const {data, isPending, error, refetch} = useQuery({
    ...apiOptions.as<Anomaly>()(
      '/organizations/$organizationIdOrSlug/anomaly-detection/anomaly/',
      {path: {organizationIdOrSlug: slug}, query: {investigationId}, staleTime: 30_000}
    ),
    refetchInterval: query => (query.state.data?.json.isOpen ? 60_000 : false),
  });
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

export default function AnomalyView() {
  return (
    <InvestigationAccess>
      <AnomalyLoader />
    </InvestigationAccess>
  );
}
