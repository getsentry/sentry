import {useCallback, useState} from 'react';
import {IconIssues} from '@sentry/icons/issues';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Flex} from '@sentry/scraps/layout';

import {AreaChart} from 'sentry/components/charts/areaChart';
import {Placeholder} from 'sentry/components/placeholder';
import {SeerEmbedBlock} from 'sentry/components/seer/markdown/embeds/components/seerEmbedBlock';
import {t} from 'sentry/locale';
import type {MetricDetector} from 'sentry/types/workflowEngine/detectors';
import {getUtcDateString} from 'sentry/utils/dates';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useOrganization} from 'sentry/utils/useOrganization';
import {limitDateTimeParamsToMaxPoints} from 'sentry/views/detectors/components/details/common/buildDetectorZoomQuery';
import {useMetricDetectorChart} from 'sentry/views/detectors/components/details/metric/chart';
import {useDetectorQuery} from 'sentry/views/detectors/hooks';
import {useOpenPeriods} from 'sentry/views/detectors/hooks/useOpenPeriods';
import type {TriggerChartSource} from 'sentry/views/investigations/source';

const CHART_HEIGHT = 180;

type ChartRange = {end: string; start: string};

/**
 * The metric that started a breached metric investigation, over the window Seer
 * looks at, with the breach that triggered it highlighted.
 */
export function InvestigationTriggerChart({trigger}: {trigger: TriggerChartSource}) {
  const organization = useOrganization();
  // Zoom stays on the card instead of the URL, which belongs to the notebook.
  const [zoom, setZoom] = useState<ChartRange | null>(null);
  const onZoom = useCallback(
    ({start, end}: {end: number; start: number}) =>
      setZoom({start: getUtcDateString(start), end: getUtcDateString(end)}),
    []
  );
  const {
    data: detector,
    isPending,
    isError,
    error,
  } = useDetectorQuery<MetricDetector>(trigger.detectorId);

  return (
    <SeerEmbedBlock
      testId="investigation-trigger-chart"
      title={trigger.monitorName}
      href={`/organizations/${organization.slug}/issues/${trigger.groupId}/`}
      icon={IconIssues}
      linkLabel={t('View Issue')}
      actions={
        zoom ? (
          <Button size="zero" variant="transparent" onClick={() => setZoom(null)}>
            {t('Reset zoom')}
          </Button>
        ) : undefined
      }
    >
      {isError ? (
        <Alert variant="danger">
          {error instanceof RequestError && error.status === 404
            ? t('The monitor that triggered this investigation no longer exists.')
            : t('The monitor that triggered this investigation could not be loaded.')}
        </Alert>
      ) : isPending ? (
        <TriggerChartPlaceholder />
      ) : (
        <TriggerChartContent
          detector={detector}
          range={zoom ?? trigger}
          trigger={trigger}
          onZoom={onZoom}
        />
      )}
    </SeerEmbedBlock>
  );
}

function TriggerChartContent({
  detector,
  onZoom,
  range,
  trigger,
}: {
  detector: MetricDetector;
  onZoom: (range: {end: number; start: number}) => void;
  range: ChartRange;
  trigger: TriggerChartSource;
}) {
  const {dateTimeParams} = limitDateTimeParamsToMaxPoints({
    start: range.start,
    end: range.end,
    intervalSeconds: detector.dataSources[0]?.queryObj?.snubaQuery?.timeWindow,
  });
  const {data: openPeriods = []} = useOpenPeriods({
    groupId: trigger.groupId,
    ...dateTimeParams,
  });
  const {chartProps, isLoading, error} = useMetricDetectorChart({
    detector,
    openPeriods,
    highlightedOpenPeriodId: trigger.openPeriodId,
    onZoom,
    height: CHART_HEIGHT,
    ...dateTimeParams,
  });

  if (isLoading) {
    return <TriggerChartPlaceholder />;
  }
  if (error) {
    return <Alert variant="danger">{t('Unable to load the metric.')}</Alert>;
  }
  return <AreaChart {...chartProps} />;
}

function TriggerChartPlaceholder() {
  return (
    <Flex align="center" justify="center" height={`${CHART_HEIGHT}px`}>
      <Placeholder height="100%" />
    </Flex>
  );
}
