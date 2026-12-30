import {Fragment, memo, useRef, useState, type ReactNode, type RefObject} from 'react';
import {IconChevron} from '@sentry/icons/chevron';

import {Button} from '@sentry/scraps/button';
import type {MenuItemProps} from '@sentry/scraps/dropdownMenu';
import {InfoText} from '@sentry/scraps/info';
import {Flex} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import ProjectBadge from 'sentry/components/idBadge/projectBadge';
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {TimeSince} from 'sentry/components/timeSince';
import {t} from 'sentry/locale';
import type {PageFilters} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';
import type {TableDataRow} from 'sentry/utils/discover/discoverQuery';
import type {EventsMetaType} from 'sentry/utils/discover/eventView';
import type {ColumnValueType} from 'sentry/utils/discover/fields';
import {getShortEventId} from 'sentry/utils/events';
import {FieldValueType} from 'sentry/utils/fields';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {Actions} from 'sentry/views/discover/table/cellAction';
import type {TableColumn} from 'sentry/views/discover/table/types';
import {ALLOWED_CELL_ACTIONS} from 'sentry/views/explore/components/cellActions';
import {Mode} from 'sentry/views/explore/contexts/pageParamsContext/mode';
import {
  DEFAULT_YAXIS_BY_TYPE,
  EXEMPLAR_METRIC_TYPE,
  OTLP_METRICS_ORIGIN,
} from 'sentry/views/explore/metrics/constants';
import {
  defaultAggregateSortBys,
  defaultMetricQuery,
  stripMetricParamsFromLocation,
} from 'sentry/views/explore/metrics/metricQuery';
import {MetricTypeBadge} from 'sentry/views/explore/metrics/metricToolbar/metricOptionLabel';
import {
  DEFAULT_METRICS_SAMPLES_TABLE_SOURCE,
  isEmbeddedMetricsSamplesTableSource,
  TraceMetricKnownFieldKey,
  VirtualTableSampleColumnKey,
  type MetricsSamplesTableSource,
  type SampleTableColumnKey,
  type TraceMetricEventsResponseItem,
} from 'sentry/views/explore/metrics/types';
import {
  getMetricTableColumnType,
  getMetricsUrl,
  makeMetricsAggregate,
} from 'sentry/views/explore/metrics/utils';
import {VisualizeFunction} from 'sentry/views/explore/queryParams/visualize';
import {FieldRenderer} from 'sentry/views/explore/tables/fieldRenderer';
import {getExploreUrl} from 'sentry/views/explore/utils';
import {TraceViewSources} from 'sentry/views/performance/traceDetails/traceHeader/traceViewSources';
import {getTraceDetailsUrl} from 'sentry/views/performance/traceDetails/traceUrl';
import {TraceLayoutTabKeys} from 'sentry/views/performance/traceDetails/useTraceLayoutTabs';

import {MetricDetails} from './metricDetails';
import {
  NumericSimpleTableRowCell,
  StickyTableRow,
  StyledSimpleTableRowCell,
  WrappingText,
} from './metricInfoTabStyles';
import {StyledTimestampWrapper} from './styles';

const VALUE_COLUMN_MIN_WIDTH = '50px';
const VIEW_CONNECTED_TRACES_REFERRER = 'trace-metrics-samples-table-connected-traces';
const OPEN_IN_EXPLORE_REFERRER = 'trace-metrics-samples-table-open-in-explore';
const ISSUE_DETAILS_CELL_ACTIONS = ALLOWED_CELL_ACTIONS.filter(
  action =>
    ![
      Actions.ADD,
      Actions.EXCLUDE,
      Actions.SHOW_GREATER_THAN,
      Actions.SHOW_LESS_THAN,
    ].includes(action)
);

const getExtraMenuItems = ({
  field,
  organization,
  row,
  selection,
  source,
}: {
  field: SampleTableColumnKey;
  organization: Organization;
  row: TraceMetricEventsResponseItem;
  selection: PageFilters;
  source: MetricsSamplesTableSource;
}): MenuItemProps[] | undefined => {
  if (
    !isEmbeddedMetricsSamplesTableSource(source) ||
    field !== TraceMetricKnownFieldKey.METRIC_NAME
  ) {
    return undefined;
  }

  const metricName = row[TraceMetricKnownFieldKey.METRIC_NAME];
  const metricType = row[TraceMetricKnownFieldKey.METRIC_TYPE];
  if (metricName.length === 0 || metricType.length === 0) {
    return undefined;
  }

  const metricUnit = row[TraceMetricKnownFieldKey.METRIC_UNIT];
  const metric = {
    name: metricName,
    // Samples of an OTLP metric are exemplar rows, which the row type doesn't model
    type: (metricType as string) === EXEMPLAR_METRIC_TYPE ? 'histogram' : metricType,
    unit: metricUnit?.length > 0 ? metricUnit : undefined,
  };
  const aggregateFields = [
    new VisualizeFunction(
      makeMetricsAggregate({
        aggregate: DEFAULT_YAXIS_BY_TYPE[metric.type] ?? 'sum',
        traceMetric: metric,
      })
    ),
  ];

  return [
    {
      key: 'view-connected-traces',
      label: t('View connected traces'),
      to: getExploreUrl({
        organization,
        mode: Mode.SAMPLES,
        referrer: VIEW_CONNECTED_TRACES_REFERRER,
        selection: {
          ...selection,
          datetime: {period: '24h', start: null, end: null, utc: selection.datetime.utc},
        },
        crossEvents: [{type: 'metrics', query: '', metric}],
      }),
    },
    {
      key: 'open-in-explore',
      label: t('Open in Explore'),
      to: getMetricsUrl({
        organization,
        referrer: OPEN_IN_EXPLORE_REFERRER,
        selection,
        metricQueries: [
          {
            metric,
            queryParams: defaultMetricQuery().queryParams.replace({
              aggregateFields,
              aggregateSortBys: defaultAggregateSortBys(aggregateFields),
            }),
          },
        ],
      }),
    },
  ];
};

/**
 * OTLP data points and exemplars without a trace are stored under a random trace ID.
 * Only rows of a real trace have a span.
 */
function hasTrace(row: TraceMetricEventsResponseItem) {
  return (
    row[TraceMetricKnownFieldKey.ORIGIN] !== OTLP_METRICS_ORIGIN ||
    Boolean(
      row[TraceMetricKnownFieldKey.OLD_SPAN_ID] || row[TraceMetricKnownFieldKey.SPAN_ID]
    )
  );
}

interface SampleTableRowProps {
  columns: SampleTableColumnKey[];
  meta: EventsMetaType;
  row: TraceMetricEventsResponseItem;
  ref?: RefObject<HTMLTableRowElement | null>;
  routingHint?: string;
  source?: MetricsSamplesTableSource;
  valueFilterKey?: string;
}

function FieldCellWrapper({
  field,
  children,
  index,
  source = DEFAULT_METRICS_SAMPLES_TABLE_SOURCE,
}: {
  children: ReactNode;
  field: SampleTableColumnKey;
  index: number;
  source?: MetricsSamplesTableSource;
}) {
  const columnType = getMetricTableColumnType(field);
  const hasPadding = field !== VirtualTableSampleColumnKey.EXPAND_ROW;
  if (columnType === 'metric_value') {
    return (
      <NumericSimpleTableRowCell
        key={index}
        style={{minWidth: VALUE_COLUMN_MIN_WIDTH}}
        source={source}
      >
        {children}
      </NumericSimpleTableRowCell>
    );
  }
  return (
    <StyledSimpleTableRowCell key={index} source={source} noPadding={!hasPadding}>
      {children}
    </StyledSimpleTableRowCell>
  );
}

function MetricTimestampCell({
  timestamp,
}: {
  timestamp: React.ComponentProps<typeof TimeSince>['date'] | undefined;
}) {
  if (timestamp === undefined) {
    return null;
  }

  return (
    <StyledTimestampWrapper>
      <TimeSince date={timestamp} unitStyle="short" tooltipShowSeconds />
    </StyledTimestampWrapper>
  );
}

function MetricDefaultCell({
  field,
  meta,
  organization,
  row,
  selection,
  source,
  valueFilterKey,
}: {
  field: SampleTableColumnKey;
  meta: EventsMetaType;
  organization: Organization;
  row: TraceMetricEventsResponseItem;
  selection: PageFilters;
  source: MetricsSamplesTableSource;
  valueFilterKey?: string;
}) {
  // For the metric value column, keep column.type as 'number' so that
  // CellAction/updateQuery adds the raw numeric value to the filter
  // instead of converting it with a duration assumption. The renderer
  // still picks up the correct formatter via meta.fields/meta.units.
  const isMetricValue = field === TraceMetricKnownFieldKey.METRIC_VALUE;
  const shouldRemoveAddFilter = source === 'issueDetails';
  const discoverColumn: TableColumn<keyof TableDataRow> = {
    column: {field, kind: 'field'},
    name: isMetricValue && valueFilterKey ? valueFilterKey : field,
    key: field,
    isSortable: true,
    type: isMetricValue
      ? 'number'
      : ((meta?.fields?.[field] as ColumnValueType) ?? FieldValueType.STRING),
  };

  const renderedField = (
    <FieldRenderer
      column={discoverColumn}
      data={row}
      unit={meta?.units?.[field]}
      meta={meta}
      tooltipTitle={
        isMetricValue ? String(row[TraceMetricKnownFieldKey.METRIC_VALUE]) : undefined
      }
      extraMenuItems={getExtraMenuItems({field, organization, row, selection, source})}
      allowActions={shouldRemoveAddFilter ? ISSUE_DETAILS_CELL_ACTIONS : undefined}
    />
  );

  // Unlike the value of an exemplar, that of a histogram row isn't a single measurement
  if (isMetricValue && row[TraceMetricKnownFieldKey.METRIC_TYPE] === 'histogram') {
    return (
      <Flex align="center" gap="xs">
        <Text variant="muted">{t('sum')}</Text>
        {renderedField}
      </Flex>
    );
  }

  return renderedField;
}

function TraceLinkCell({
  organization,
  row,
  selection,
}: {
  organization: Organization;
  row: TraceMetricEventsResponseItem;
  selection: PageFilters;
}) {
  const location = useLocation();
  const traceId = row[TraceMetricKnownFieldKey.TRACE];
  const timestamp = row[TraceMetricKnownFieldKey.TIMESTAMP];
  const spanId = row[TraceMetricKnownFieldKey.SPAN_ID];
  const oldSpanId = row[TraceMetricKnownFieldKey.OLD_SPAN_ID] as string;
  const spanIdToUse = oldSpanId || spanId;
  const target = getTraceDetailsUrl({
    organization,
    traceSlug: traceId,
    dateSelection: normalizeDateTimeParams(selection.datetime),
    timestamp,
    location: stripMetricParamsFromLocation(location),
    source: TraceViewSources.TRACE_METRICS,
    spanId: spanIdToUse || undefined,
    // tab: spanIdToUse ? TraceLayoutTabKeys.WATERFALL : TraceLayoutTabKeys.METRICS, // TODO: Can use this if want to go to the waterfall view if we add metrics to span details.
    tab: TraceLayoutTabKeys.METRICS,
  });

  return (
    <WrappingText>
      <Link to={target} style={{minWidth: '66px'}}>
        {getShortEventId(traceId)}
      </Link>
    </WrappingText>
  );
}

export const SampleTableRow = memo(function SampleTableRow({
  routingHint,
  row,
  columns,
  meta,
  source = DEFAULT_METRICS_SAMPLES_TABLE_SOURCE,
  valueFilterKey,
  ref,
}: SampleTableRowProps) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const [isExpanded, setIsExpanded] = useState(false);
  const measureRef = useRef<HTMLTableRowElement>(null);
  const projects = useProjects();
  const projectId = row[TraceMetricKnownFieldKey.PROJECT_ID];
  const project = projects.projects.find(p => p.id === '' + projectId);
  const projectSlug = project?.slug ?? '';
  const isEmbedded = isEmbeddedMetricsSamplesTableSource(source);

  const renderExpandRowCell = () => {
    return (
      <Button
        icon={<IconChevron size="xs" direction={isExpanded ? 'down' : 'right'} />}
        aria-label={t('Toggle trace details')}
        aria-expanded={isExpanded}
        size={isEmbedded ? 'zero' : 'sm'}
        variant="transparent"
        onClick={() => setIsExpanded(!isExpanded)}
      />
    );
  };

  const renderTraceCell = () =>
    hasTrace(row) ? (
      <TraceLinkCell organization={organization} row={row} selection={selection} />
    ) : (
      <InfoText
        variant="muted"
        title={t(
          'This OpenTelemetry data point combines measurements from any number of traces. Record exemplars in your OpenTelemetry SDK to link samples to traces.'
        )}
      >
        {t('No trace')}
      </InfoText>
    );

  const renderMetricTypeCell = () => {
    return <MetricTypeBadge metricType={row[TraceMetricKnownFieldKey.METRIC_TYPE]} />;
  };

  const renderProjectCell = () => {
    return (
      <Flex align="center" minWidth="0" width="100%">
        <ProjectBadge
          avatarSize={14}
          project={project ?? {slug: projectSlug}}
          disableLink
        />
      </Flex>
    );
  };

  const renderMap: Record<SampleTableColumnKey, () => ReactNode> = {
    [VirtualTableSampleColumnKey.EXPAND_ROW]: renderExpandRowCell,
    [TraceMetricKnownFieldKey.TRACE]: renderTraceCell,
    [TraceMetricKnownFieldKey.TIMESTAMP]: () => (
      <MetricTimestampCell timestamp={row[TraceMetricKnownFieldKey.TIMESTAMP]} />
    ),
    [VirtualTableSampleColumnKey.PROJECT_BADGE]: renderProjectCell,
    [TraceMetricKnownFieldKey.METRIC_TYPE]: renderMetricTypeCell,
  };

  const renderFieldCell = (field: SampleTableColumnKey) => {
    const renderCell = renderMap[field];
    if (renderCell) {
      return renderCell();
    }

    return (
      <MetricDefaultCell
        field={field}
        meta={meta}
        organization={organization}
        row={row}
        selection={selection}
        source={source}
        valueFilterKey={valueFilterKey}
      />
    );
  };

  return (
    <Fragment>
      <StickyTableRow ref={ref} sticky={isExpanded ? true : undefined}>
        {columns.map((field, i) => {
          const cellContent = renderFieldCell(field);

          return (
            <FieldCellWrapper key={i} field={field} index={i} source={source}>
              {cellContent}
            </FieldCellWrapper>
          );
        })}
      </StickyTableRow>
      {isExpanded && (
        <MetricDetails
          dataRow={row}
          routingHint={routingHint}
          ref={measureRef}
          showTelemetry={source === 'metricsPage' && hasTrace(row)}
        />
      )}
    </Fragment>
  );
});
