import {useMemo} from 'react';
import styled from '@emotion/styled';

import {Table} from '@sentry/scraps/table';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import type {EventsMetaType} from 'sentry/utils/discover/eventView';
import {EXPLORE_FIVE_MIN_STALE_TIME} from 'sentry/views/explore/constants';
import {
  getTraceSamplesTableFields,
  TraceSamplesTableColumns,
  TraceSamplesTableEmbeddedColumns,
} from 'sentry/views/explore/metrics/constants';
import {useMetricSamplesTable} from 'sentry/views/explore/metrics/hooks/useMetricSamplesTable';
import {TRACE_METRICS_INGESTION_DELAY_SECONDS} from 'sentry/views/explore/metrics/ingestionDelay';
import type {TraceMetric} from 'sentry/views/explore/metrics/metricQuery';
import {
  DEFAULT_METRICS_SAMPLES_TABLE_SOURCE,
  isEmbeddedMetricsSamplesTableSource,
  type MetricsSamplesTableSource,
  TraceMetricKnownFieldKey,
  type TraceMetricEventsResponseItem,
} from 'sentry/views/explore/metrics/types';
import {mapMetricUnitToFieldType} from 'sentry/views/explore/metrics/utils';
import {findVirtualTraceMetric} from 'sentry/views/explore/metrics/virtualMetrics';
import {GenericWidgetEmptyStateWarning} from 'sentry/views/performance/landing/widgets/components/selectableList';

import {
  LoadingMaskRow,
  StyledSimpleTable,
  TransparentLoadingMask,
} from './metricInfoTabStyles';
import {MetricsSamplesTableHeader} from './metricsSamplesTableHeader';
import {SampleTableRow} from './metricsSamplesTableRow';

const RESULT_LIMIT = 50;
const EMBEDDED_RESULT_LIMIT = 100;
const EMPTY_META: EventsMetaType = {fields: {}, units: {}};

interface MetricsSamplesTableProps {
  isMetricOptionsEmpty?: boolean;
  overrideTableData?: TraceMetricEventsResponseItem[];
  overrideTableRoutingHint?: string;
  requiredQuery?: string;
  source?: MetricsSamplesTableSource;
  traceMetric?: TraceMetric;
}

export function MetricsSamplesTable({
  traceMetric,
  source = DEFAULT_METRICS_SAMPLES_TABLE_SOURCE,
  isMetricOptionsEmpty,
  overrideTableData,
  overrideTableRoutingHint,
  requiredQuery,
}: MetricsSamplesTableProps) {
  const isEmbedded = isEmbeddedMetricsSamplesTableSource(source);
  const columns = isEmbedded
    ? TraceSamplesTableEmbeddedColumns
    : TraceSamplesTableColumns;
  const fields = getTraceSamplesTableFields(columns);

  const {
    result: {data},
    meta = EMPTY_META,
    error,
    isFetching,
  } = useMetricSamplesTable({
    disabled: isEmbedded
      ? !!overrideTableData
      : !traceMetric?.name || isMetricOptionsEmpty,
    limit: isEmbedded ? EMBEDDED_RESULT_LIMIT : RESULT_LIMIT,
    traceMetric,
    fields,
    ingestionDelaySeconds: TRACE_METRICS_INGESTION_DELAY_SECONDS,
    staleTime: EXPLORE_FIVE_MIN_STALE_TIME,
    requiredQuery,
  });

  const metaWithValueUnit = useMemo<EventsMetaType>(() => {
    const {fieldType, unit} = mapMetricUnitToFieldType(traceMetric?.unit);
    return {
      ...meta,
      fields: {...meta.fields, [TraceMetricKnownFieldKey.METRIC_VALUE]: fieldType},
      units: {...meta.units, [TraceMetricKnownFieldKey.METRIC_VALUE]: unit ?? ''},
    };
  }, [meta, traceMetric?.unit]);

  const attribute = traceMetric && findVirtualTraceMetric(traceMetric)?.attribute;
  const rows = attribute
    ? data?.map(row => ({
        ...row,
        [TraceMetricKnownFieldKey.METRIC_VALUE]: Number(row[attribute]),
      }))
    : data;
  const valueFilterKey = attribute?.replace(',percentage]', ',number]');

  return (
    <SimpleTableGrid
      header={<MetricsSamplesTableHeader columns={columns} source={source} />}
      source={source}
    >
      {isFetching && (
        <LoadingMaskRow>
          <TransparentLoadingMask />
        </LoadingMaskRow>
      )}
      {!overrideTableData?.length && error ? (
        <Table.Error />
      ) : overrideTableData?.length || rows?.length ? (
        (overrideTableData ?? rows ?? []).map((row, i) => (
          <SampleTableRow
            key={i}
            row={row}
            columns={columns}
            meta={metaWithValueUnit}
            routingHint={overrideTableData ? overrideTableRoutingHint : meta.routingHint}
            source={source}
            valueFilterKey={valueFilterKey}
          />
        ))
      ) : isFetching ? (
        <Table.Empty style={{minHeight: '140px'}}>
          <LoadingIndicator size={40} style={{margin: '1em 1em'}} />
        </Table.Empty>
      ) : (
        <Table.Empty style={{minHeight: '140px'}}>
          <GenericWidgetEmptyStateWarning
            title={t('No samples found')}
            message={
              // Samples of an OTLP histogram are its exemplars
              traceMetric?.type === 'histogram'
                ? t(
                    'Samples for OpenTelemetry histograms come from exemplars. Make sure your OpenTelemetry SDK records exemplars for this metric.'
                  )
                : ''
            }
          />
        </Table.Empty>
      )}
    </SimpleTableGrid>
  );
}

const SimpleTableGrid = styled(StyledSimpleTable)<{source: MetricsSamplesTableSource}>`
  grid-template-columns: ${p =>
    isEmbeddedMetricsSamplesTableSource(p.source)
      ? `${p.theme.space['3xl']} min-content min-content minmax(0, 1fr) min-content min-content`
      : `${p.theme.space['3xl']} min-content minmax(0, 1fr) min-content min-content`};
  grid-column: 1 / -1;
`;
