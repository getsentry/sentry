import {LinkButton} from '@sentry/scraps/button';
import {Container, Flex} from '@sentry/scraps/layout';
import {Heading} from '@sentry/scraps/text';

import {AreaChart} from 'sentry/components/charts/areaChart';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useMetricQueryChart} from 'sentry/views/detectors/components/details/metric/chart';
import {getDetectorOpenInDestination} from 'sentry/views/detectors/components/details/metric/getDetectorOpenInDestination';
import {useDetectorQuery} from 'sentry/views/detectors/hooks';
import {useOpenPeriods} from 'sentry/views/detectors/hooks/useOpenPeriods';
import type {InvestigationHighlightQuery} from 'sentry/views/investigations/types';

export function InvestigationHighlight({
  query,
  groupId,
}: {
  groupId: string | null;
  query: InvestigationHighlightQuery;
}) {
  const organization = useOrganization();
  const {monitorId, start, end, projectId, snubaQuery, title} = query;
  const {data: monitor} = useDetectorQuery(monitorId ?? '', {enabled: !!monitorId});
  const {data: openPeriods = []} = useOpenPeriods(
    {groupId: groupId ?? '', start, end},
    {enabled: !!monitorId && !!groupId}
  );
  const chart = useMetricQueryChart({
    // A later monitor edit can change the thresholds or the units of the original query.
    detector:
      monitor?.type === 'metric_issue' &&
      Date.parse(monitor.dateUpdated) <= Date.parse(end)
        ? monitor
        : undefined,
    projectId,
    snubaQuery,
    start,
    end,
    openPeriods,
    disableZoom: true,
  });
  // The chart fills empty buckets with zero. A measured zero is still a sample.
  if (
    !chart.chartProps ||
    !chart.eventStats?.some(([, bucket]) =>
      bucket.some(({count}) => Number.isFinite(count))
    )
  ) {
    return null;
  }
  const scope = {
    organization,
    projectId,
    start,
    end,
    detectorName: title,
    aggregateOnly: true,
  };
  const destination = getDetectorOpenInDestination({...scope, snubaQuery});
  const requests =
    query.requestsQuery &&
    getDetectorOpenInDestination({...scope, snubaQuery: query.requestsQuery});
  return (
    <Container background="primary" borderColor="primary" radius="md" padding="lg">
      <Flex align="center" gap="sm" justify="between">
        <Heading as="h2" size="md">
          {title}
        </Heading>
        <Flex gap="sm">
          {destination && (
            <LinkButton size="xs" to={destination.to}>
              {requests ? t('Errors') : destination.buttonText}
            </LinkButton>
          )}
          {requests && (
            <LinkButton size="xs" to={requests.to}>
              {t('Requests')}
            </LinkButton>
          )}
        </Flex>
      </Flex>
      <AreaChart {...chart.chartProps} />
    </Container>
  );
}
