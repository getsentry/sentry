import {Fragment} from 'react';

import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {DatePageFilter} from 'sentry/components/pageFilters/date/datePageFilter';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {DetailLayout} from 'sentry/components/workflowEngine/layout/detail';
import {DetailSection} from 'sentry/components/workflowEngine/ui/detailSection';
import {t} from 'sentry/locale';
import type {SessionHealthDetector} from 'sentry/types/workflowEngine/detectors';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useFetchEventsTimeSeries} from 'sentry/utils/timeSeries/useFetchEventsTimeSeries';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {Line} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/line';
import {TimeSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/timeSeriesWidget/timeSeriesWidgetVisualization';
import {Widget} from 'sentry/views/dashboards/widgets/widget/widget';
import {
  DisableDetectorAction,
  DuplicateDetectorAction,
  EditDetectorAction,
} from 'sentry/views/detectors/components/details/common/actions';
import {DetectorDetailsAssignee} from 'sentry/views/detectors/components/details/common/assignee';
import {DetectorDetailsAutomations} from 'sentry/views/detectors/components/details/common/automations';
import {DetectorDetailsDescription} from 'sentry/views/detectors/components/details/common/description';
import {DisabledAlert} from 'sentry/views/detectors/components/details/common/disabledAlert';
import {DetectorExtraDetails} from 'sentry/views/detectors/components/details/common/extraDetails';
import {DetectorDetailsHeader} from 'sentry/views/detectors/components/details/common/header';
import {DetectorDetailsOpenPeriodIssues} from 'sentry/views/detectors/components/details/common/openPeriodIssues';
import {describeSessionHealthDetector} from 'sentry/views/detectors/components/forms/sessionHealth/sessionHealthFormData';
import {
  markerRateField,
  SESSIONS_REFERRER,
  useHealthMarkers,
} from 'sentry/views/explore/sessions/api';

/**
 * The sessions column a monitor's rate is, to chart it the way the Sessions page does.
 */
export function useSessionHealthRateField(detector: SessionHealthDetector) {
  const {markers} = useHealthMarkers({projects: [Number(detector.projectId)]});
  const {config} = detector;
  switch (config.metric) {
    case 'marker_rate': {
      const marker = markers.find(m => m.id === config.markerId);
      return marker
        ? {field: markerRateField(marker.query), name: marker.name}
        : {field: null, name: config.markerId ?? ''};
    }
    case 'healthy_rate':
      return {field: 'healthy_rate()', name: t('Healthy sessions')};
    case 'crash_free_rate':
      return {field: 'crash_free_rate()', name: t('Crash-free sessions')};
    case 'classifier_rate':
      return {
        field: `classifier_rate(${config.classifier})`,
        name: config.classifier ?? '',
      };
    default:
      return {field: null, name: ''};
  }
}

function SessionHealthRateChart({detector}: {detector: SessionHealthDetector}) {
  const {field, name} = useSessionHealthRateField(detector);
  const {selection} = usePageFilters();
  const environment = detector.config.environment;
  const pageFilters = {
    ...selection,
    projects: [Number(detector.projectId)],
    environments: environment ? [environment] : [],
  };
  const {data, isPending, error} = useFetchEventsTimeSeries(
    DiscoverDatasets.SESSIONS,
    {
      yAxis: field ? [field] : [],
      query: new MutableSearch(detector.config.query ?? ''),
      enabled: !!field,
      pageFilters,
    },
    `${SESSIONS_REFERRER}.monitor`
  );
  return (
    <Widget
      Title={<Widget.WidgetTitle title={name} />}
      height={260}
      Visualization={
        field ? (
          isPending ? (
            <TimeSeriesWidgetVisualization.LoadingPlaceholder />
          ) : error ? (
            <Widget.WidgetError error={error} />
          ) : (
            <TimeSeriesWidgetVisualization
              pageFilters={pageFilters}
              plottables={(data?.timeSeries ?? []).map(series => new Line(series))}
            />
          )
        ) : (
          <Text variant="danger">
            {t('This monitor’s health marker no longer exists.')}
          </Text>
        )
      }
    />
  );
}

export function SessionHealthDetectorDetails({
  detector,
}: {
  detector: SessionHealthDetector;
}) {
  const {name} = useSessionHealthRateField(detector);
  return (
    <DetailLayout>
      <DetectorDetailsHeader detector={detector} />
      <DetailLayout.Body>
        <DetailLayout.Main>
          <DisabledAlert
            detector={detector}
            message={t('This monitor is disabled and not creating issues.')}
          />
          <Flex align="center" justify="between" gap="md">
            <DatePageFilter />
            <Flex flex={1} justify="end" gap="md">
              <DisableDetectorAction detector={detector} />
              <DuplicateDetectorAction detector={detector} />
              <EditDetectorAction detector={detector} />
            </Flex>
          </Flex>
          <ErrorBoundary mini>
            <SessionHealthRateChart detector={detector} />
          </ErrorBoundary>
          <ErrorBoundary mini>
            <DetectorDetailsOpenPeriodIssues detector={detector} />
          </ErrorBoundary>
          <DetectorDetailsAutomations detector={detector} />
        </DetailLayout.Main>
        <DetailLayout.Sidebar>
          <Fragment>
            <DetailSection title={t('Detect')}>
              <Text>{describeSessionHealthDetector(detector, name)}</Text>
              {detector.config.query ? (
                <Text size="sm" variant="muted" monospace>
                  {detector.config.query}
                </Text>
              ) : null}
            </DetailSection>
            <DetectorDetailsAssignee owner={detector.owner} />
            <DetectorDetailsDescription description={detector.description} />
            <DetectorExtraDetails>
              <DetectorExtraDetails.DateCreated detector={detector} />
              <DetectorExtraDetails.CreatedBy detector={detector} />
              <DetectorExtraDetails.LastModified detector={detector} />
              <DetectorExtraDetails.Environment detector={detector} />
            </DetectorExtraDetails>
          </Fragment>
        </DetailLayout.Sidebar>
      </DetailLayout.Body>
    </DetailLayout>
  );
}
