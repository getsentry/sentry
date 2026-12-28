import {Fragment, memo, useMemo} from 'react';

import {t} from 'sentry/locale';
import {type QueryFieldValue} from 'sentry/utils/discover/fields';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useTags} from 'sentry/utils/useTags';
import {getDatasetConfig} from 'sentry/views/dashboards/datasetConfig/base';
import {useTraceMetricsSearchScope} from 'sentry/views/dashboards/datasetConfig/traceMetrics';
import {WidgetType} from 'sentry/views/dashboards/types';
import {GroupBySelector} from 'sentry/views/dashboards/widgetBuilder/buildSteps/groupByStep/groupBySelector';
import {useWidgetBuilderContext} from 'sentry/views/dashboards/widgetBuilder/contexts/widgetBuilderContext';
import {useDisableTransactionWidget} from 'sentry/views/dashboards/widgetBuilder/hooks/useDisableTransactionWidget';
import {BuilderStateAction} from 'sentry/views/dashboards/widgetBuilder/hooks/useWidgetBuilderState';
import {useWidgetBuilderTraceItemConfig} from 'sentry/views/dashboards/widgetBuilder/hooks/useWidgetBuilderTraceItemConfig';
import {FieldValueKind} from 'sentry/views/discover/table/types';
import {HIDDEN_PREPROD_ATTRIBUTES} from 'sentry/views/explore/constants';
import {
  type TraceItemAttributeConfig,
  useTraceItemDatasetAttributes,
} from 'sentry/views/explore/hooks/useTraceItemAttributes';
import {HiddenTraceMetricGroupByFields} from 'sentry/views/explore/metrics/constants';
import {useHiddenTraceMetricFields} from 'sentry/views/explore/metrics/hooks/useHiddenTraceMetricFields';

import {SectionHeader} from './common/sectionHeader';

interface WidgetBuilderGroupBySelectorProps {
  preserveAggregateFields?: boolean;
}

export function WidgetBuilderGroupBySelector({
  preserveAggregateFields = false,
}: WidgetBuilderGroupBySelectorProps) {
  const {state, dispatch} = useWidgetBuilderContext();
  const disableTransactionWidget = useDisableTransactionWidget();

  const {traceMetrics} = useTraceMetricsSearchScope();
  const hiddenTraceMetricFields = useHiddenTraceMetricFields(
    traceMetrics,
    HiddenTraceMetricGroupByFields
  );

  let hiddenKeys: string[] | undefined;
  if (state.dataset === WidgetType.TRACEMETRICS) {
    hiddenKeys = hiddenTraceMetricFields;
  } else if (state.dataset === WidgetType.PREPROD_APP_SIZE) {
    hiddenKeys = HIDDEN_PREPROD_ATTRIBUTES;
  }
  const traceItemConfig = useWidgetBuilderTraceItemConfig();
  return (
    <GroupByFields
      {...traceItemConfig}
      dataset={state.dataset}
      fields={state.fields}
      preserveAggregateFields={preserveAggregateFields}
      hiddenKeys={hiddenKeys}
      disabled={disableTransactionWidget}
      dispatch={dispatch}
    />
  );
}

interface GroupByFieldsProps extends TraceItemAttributeConfig {
  disabled: boolean;
  dispatch: ReturnType<typeof useWidgetBuilderContext>['dispatch'];
  preserveAggregateFields: boolean;
  dataset?: WidgetType;
  fields?: QueryFieldValue[];
  hiddenKeys?: string[];
}

// Keep unrelated builder edits from rebuilding the attribute lists for every group.
const GroupByFields = memo(function GroupByFields({
  dataset,
  fields,
  disabled,
  dispatch,
  preserveAggregateFields,
  hiddenKeys,
  traceItemType,
  ...traceItemOptions
}: GroupByFieldsProps) {
  const organization = useOrganization();
  const tags = useTags();
  const {attributes: numericSpanTags} = useTraceItemDatasetAttributes(
    traceItemType,
    traceItemOptions,
    'number',
    hiddenKeys
  );
  const {attributes: stringSpanTags} = useTraceItemDatasetAttributes(
    traceItemType,
    traceItemOptions,
    'string',
    hiddenKeys
  );
  const {attributes: booleanSpanTags} = useTraceItemDatasetAttributes(
    traceItemType,
    traceItemOptions,
    'boolean',
    hiddenKeys
  );

  const groupByOptions = useMemo(() => {
    const datasetConfig = getDatasetConfig(dataset);
    if (!datasetConfig.getGroupByFieldOptions) {
      return {};
    }

    if (
      dataset === WidgetType.SPANS ||
      dataset === WidgetType.LOGS ||
      dataset === WidgetType.TRACEMETRICS ||
      dataset === WidgetType.SESSIONS ||
      dataset === WidgetType.PREPROD_APP_SIZE
    ) {
      return datasetConfig.getGroupByFieldOptions(organization, {
        ...numericSpanTags,
        ...stringSpanTags,
        ...booleanSpanTags,
      });
    }

    return datasetConfig.getGroupByFieldOptions(organization, tags);
  }, [booleanSpanTags, numericSpanTags, organization, dataset, stringSpanTags, tags]);

  const groupByColumns = preserveAggregateFields
    ? fields?.filter(field => field.kind === FieldValueKind.FIELD)
    : fields;

  const handleGroupByChange = (newValue: QueryFieldValue[]) => {
    const nextFields = preserveAggregateFields
      ? [
          ...newValue,
          ...(fields?.filter(field => field.kind !== FieldValueKind.FIELD) ?? []),
        ]
      : newValue;
    dispatch({type: BuilderStateAction.SET_FIELDS, payload: nextFields});
  };

  return (
    <Fragment>
      <SectionHeader
        title={t('Group by')}
        tooltipText={t(
          'Aggregated data by a key attribute to calculate averages, percentiles, count and more'
        )}
        optional
      />

      <GroupBySelector
        columns={groupByColumns}
        fieldOptions={groupByOptions}
        onChange={handleGroupByChange}
        style={{paddingRight: 0}}
        widgetType={dataset}
        disable={disabled}
      />
    </Fragment>
  );
});
