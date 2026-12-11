import {Fragment} from 'react';
import {useTheme} from '@emotion/react';
import {IconJson} from '@sentry/icons/json';
import {IconWarning} from '@sentry/icons/warning';

import {LinkButton} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Separator} from '@sentry/scraps/separator';
import {Text} from '@sentry/scraps/text';

import {EmptyStreamWrapper} from 'sentry/components/emptyStateWarning';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t, tct} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getTimeStampFromTableDateField} from 'sentry/utils/dates';
import {defined} from 'sentry/utils/defined';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjectFromId} from 'sentry/utils/useProjectFromId';
import {AttributesTree} from 'sentry/views/explore/components/traceItemAttributes/attributesTree';
import {
  getScalarAttributeValue,
  getTraceItemDetailsJsonUrl,
  type TraceItemAttributeScalarValue,
  type TraceItemResponseAttribute,
} from 'sentry/views/explore/hooks/useTraceItemDetails';
import {
  LogAttributesRendererMap,
  SpanIDRenderer,
} from 'sentry/views/explore/logs/fieldRenderers';
import {
  getLogColors,
  LogAttributeTreeWrapper,
  LogDetailTableActionsCell,
  LogDetailTableBodyCell,
} from 'sentry/views/explore/logs/styles';
import {SeverityLevel} from 'sentry/views/explore/logs/utils';
import {HiddenTraceMetricDetailFields} from 'sentry/views/explore/metrics/constants';
import {useMetricTraceDetail} from 'sentry/views/explore/metrics/hooks/useMetricTraceDetail';
import {
  TraceMetricKnownFieldKey,
  type TraceMetricEventsResponseItem,
} from 'sentry/views/explore/metrics/types';
import {useMetricAttributesTreeActions} from 'sentry/views/explore/metrics/useMetricAttributesTreeActions';
import {TraceItemDataset} from 'sentry/views/explore/types';
import type {EAPTraceMeta} from 'sentry/views/performance/traceDetails/traceApi/types';
import {useTraceMeta} from 'sentry/views/performance/traceDetails/traceApi/useTraceMeta';
import {TraceViewSources} from 'sentry/views/performance/traceDetails/traceHeader/traceViewSources';

import {DetailsContent, MetricsDetailsWrapper} from './metricInfoTabStyles';

const MetricAttributesRendererMap = {
  ...LogAttributesRendererMap,
  [TraceMetricKnownFieldKey.OLD_SPAN_ID]: SpanIDRenderer,
};

function MetricDetailsEmptyState({children}: {children: React.ReactNode}) {
  return (
    <Stack align="center" paddingBottom="sm">
      <Text variant="muted">{children}</Text>
    </Stack>
  );
}

export function MetricDetails({
  dataRow,
  routingHint,
  ref,
  showTelemetry,
}: {
  dataRow: TraceMetricEventsResponseItem;
  ref: React.RefObject<HTMLTableRowElement | null>;
  showTelemetry: boolean;
  routingHint?: string;
}) {
  const theme = useTheme();
  const location = useLocation();
  const navigate = useNavigate();
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const getActions = useMetricAttributesTreeActions();
  const project = useProjectFromId({
    project_id: String(dataRow[TraceMetricKnownFieldKey.PROJECT_ID] ?? ''),
  });
  const projectSlug = project?.slug ?? '';

  const enableQueries =
    defined(dataRow[TraceMetricKnownFieldKey.ID]) &&
    defined(dataRow[TraceMetricKnownFieldKey.PROJECT_ID]) &&
    defined(dataRow[TraceMetricKnownFieldKey.TRACE]);
  const timestamp = getTimeStampFromTableDateField(
    dataRow[TraceMetricKnownFieldKey.TIMESTAMP]
  );

  const {
    data: traceDetailsData,
    isLoading: isTraceDetailsLoading,
    isError,
  } = useMetricTraceDetail({
    metricId: String(dataRow[TraceMetricKnownFieldKey.ID] ?? ''),
    projectId: String(dataRow[TraceMetricKnownFieldKey.PROJECT_ID] ?? ''),
    traceId: String(dataRow[TraceMetricKnownFieldKey.TRACE] ?? ''),
    timestamp,
    enabled: enableQueries,
    routingHint,
  });

  const traceSlug = String(dataRow[TraceMetricKnownFieldKey.TRACE] ?? '');
  const {
    data: traceMeta,
    isLoading: isTraceMetaLoading,
    errors: traceMetaErrors,
  } = useTraceMeta(enableQueries && showTelemetry ? [{traceSlug, timestamp}] : []);

  if (isError) {
    return (
      <MetricsDetailsWrapper ref={ref}>
        <LogDetailTableBodyCell>
          <EmptyStreamWrapper>
            <IconWarning data-test-id="error-indicator" variant="muted" size="lg" />
          </EmptyStreamWrapper>
        </LogDetailTableBodyCell>
      </MetricsDetailsWrapper>
    );
  }

  if (isTraceDetailsLoading || (isTraceMetaLoading && showTelemetry)) {
    return (
      <MetricsDetailsWrapper ref={ref}>
        <LogDetailTableBodyCell>
          <LoadingIndicator />
        </LogDetailTableBodyCell>
      </MetricsDetailsWrapper>
    );
  }

  const jsonUrl = traceDetailsData
    ? getTraceItemDetailsJsonUrl({
        organizationSlug: organization.slug,
        projectSlug,
        traceItemId: String(dataRow[TraceMetricKnownFieldKey.ID] ?? ''),
        traceItemType: TraceItemDataset.TRACEMETRICS,
        traceId: traceSlug,
        timestamp,
        routingHint,
      })
    : undefined;

  const attributes: Record<string, TraceItemAttributeScalarValue> = {
    [TraceMetricKnownFieldKey.TIMESTAMP]: dataRow[TraceMetricKnownFieldKey.TIMESTAMP],
  };
  const attributeTypes: Record<string, TraceItemResponseAttribute['type']> = {};
  for (const attr of traceDetailsData?.attributes ?? []) {
    attributes[attr.name] = getScalarAttributeValue(attr);
    attributeTypes[attr.name] = attr.type;
  }
  const visibleAttributes =
    traceDetailsData?.attributes?.filter(
      attribute => !HiddenTraceMetricDetailFields.includes(attribute.name)
    ) ?? [];

  return (
    <MetricsDetailsWrapper ref={ref}>
      <LogDetailTableBodyCell>
        <DetailsContent>
          {showTelemetry ? (
            <MetricDetailsTraceSummary
              traceMeta={traceMeta}
              traceMetaErrors={traceMetaErrors}
            />
          ) : null}
          <LogAttributeTreeWrapper>
            <Stack gap="md">
              <Text bold>{t('Attributes')}</Text>
              {visibleAttributes.length > 0 ? (
                <AttributesTree
                  attributes={visibleAttributes}
                  config={{attributeDetailsType: 'tracemetric'}}
                  getCustomActions={getActions}
                  renderers={MetricAttributesRendererMap}
                  rendererExtra={{
                    attributes,
                    attributeTypes,
                    caseSensitiveHighlighting: false,
                    datetime: selection.datetime,
                    highlightTerms: [],
                    logColors: getLogColors(SeverityLevel.INFO, theme),
                    location,
                    navigate,
                    organization,
                    projectSlug,
                    project,
                    traceItemMeta: traceDetailsData?.meta,
                    traceViewSource: TraceViewSources.TRACE_METRICS,
                    theme,
                  }}
                />
              ) : (
                <MetricDetailsEmptyState>
                  {t('No attributes found for this sample')}
                </MetricDetailsEmptyState>
              )}
            </Stack>
          </LogAttributeTreeWrapper>
        </DetailsContent>
      </LogDetailTableBodyCell>
      {jsonUrl ? (
        <LogDetailTableActionsCell style={{justifyContent: 'flex-end'}}>
          <LinkButton
            variant="transparent"
            size="sm"
            href={jsonUrl}
            icon={<IconJson />}
            onClick={() =>
              trackAnalytics('metrics.table.row_json_viewed', {
                metric_id: String(dataRow[TraceMetricKnownFieldKey.ID]),
                organization,
              })
            }
          >
            {t('JSON')}
          </LinkButton>
        </LogDetailTableActionsCell>
      ) : null}
    </MetricsDetailsWrapper>
  );
}

function MetricDetailsTraceSummary({
  traceMeta,
  traceMetaErrors,
}: {
  traceMeta: EAPTraceMeta | undefined;
  traceMetaErrors: Error[];
}) {
  return (
    <Fragment>
      <Stack paddingLeft="md" paddingRight="md" paddingTop="sm">
        <Text bold>{t('Trace Summary')}</Text>
        <Flex radius="md" paddingRight="lg" paddingTop="sm" gap="lg">
          <MetricDetailsTraceSummaryContent
            traceMeta={traceMeta}
            traceMetaErrors={traceMetaErrors}
          />
        </Flex>
      </Stack>
      <Separator padding="sm" orientation="horizontal" />
    </Fragment>
  );
}

function MetricDetailsTraceSummaryContent({
  traceMeta,
  traceMetaErrors,
}: {
  traceMeta: EAPTraceMeta | undefined;
  traceMetaErrors: Error[];
}) {
  if (traceMetaErrors.length > 0) {
    return (
      <Text size="sm" monospace variant="danger">
        {t('Failed to fetch trace summary')}
      </Text>
    );
  }

  if (!traceMeta) {
    return (
      <Text size="sm" monospace variant="muted">
        {t('No trace summary found for this sample')}
      </Text>
    );
  }

  const errors = traceMeta.errorsCount;
  const logs = traceMeta.logsCount;
  const spans = traceMeta.spansCount;
  const metrics = traceMeta.metricsCount;

  return (
    <Text size="sm" monospace variant="secondary">
      {tct('Errors: [errors], Logs: [logs], Spans: [spans], Metrics: [metrics]', {
        errors,
        logs,
        spans,
        metrics,
      })}
    </Text>
  );
}
