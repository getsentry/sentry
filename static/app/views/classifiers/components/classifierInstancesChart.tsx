import {Fragment, useState} from 'react';
import {IconClock} from '@sentry/icons/clock';
import {IconGraph} from '@sentry/icons/graph';

import {CompactSelect} from '@sentry/scraps/compactSelect';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {Placeholder} from 'sentry/components/placeholder';
import {t, tn} from 'sentry/locale';
import type {PageFilters} from 'sentry/types/core';
import {formatAbbreviatedNumber} from 'sentry/utils/formatters';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';
import {getIntervalOptionsForPageFilter} from 'sentry/utils/useChartInterval';
import {useClassifiedCounts} from 'sentry/views/classifiers/hooks/useClassifiedCounts';
import {useClassifierOutput} from 'sentry/views/classifiers/hooks/useClassifierOutput';
import {useClassifierPageFilters} from 'sentry/views/classifiers/hooks/useClassifierPageFilters';
import type {TelemetryClassifier} from 'sentry/views/classifiers/types';
import {Widget} from 'sentry/views/dashboards/widgets/widget/widget';
import {EXPLORE_CHART_TYPE_OPTIONS} from 'sentry/views/explore/spans/charts';
import {ChartType} from 'sentry/views/insights/common/components/chartTypes';

const TITLE = t('Instances');

function ClassifiedCount({
  count,
  isFiltered,
  total,
  unit,
}: {
  count: number;
  isFiltered: boolean;
  total: number;
  unit: string;
}) {
  return (
    <Flex align="baseline" gap="xs">
      <Text size="xl" bold tabular>
        {formatAbbreviatedNumber(count)}
      </Text>
      <Text size="sm" variant="muted" tabular>
        {isFiltered
          ? t('of %(total)s %(unit)s (%(rate)s)', {
              total: formatAbbreviatedNumber(total),
              unit,
              rate: formatPercentage(total ? count / total : 0, 1, {minimumValue: 0.001}),
            })
          : unit}
      </Text>
    </Flex>
  );
}

interface ClassifierInstancesChartProps {
  classifier: TelemetryClassifier;
}

export function ClassifierInstancesChart({classifier}: ClassifierInstancesChartProps) {
  const selection = useClassifierPageFilters(classifier);
  const {filter, isFiltered, output} = useClassifierOutput(classifier);
  const {data: classifiedCounts, isPending: isCountPending} =
    useClassifiedCounts(classifier);
  const [chartType, setChartType] = useState(ChartType.BAR);
  const [selectedInterval, setSelectedInterval] = useState<string | null>(null);

  const intervalOptions = getIntervalOptionsForPageFilter(selection.datetime);
  const chartInterval =
    intervalOptions.find(option => option.value === selectedInterval)?.value ??
    intervalOptions.at(-1)?.value;

  const pageFilters: PageFilters = {
    ...selection,
    projects: [Number(classifier.projectId)],
  };

  const chartIcon =
    chartType === ChartType.LINE ? 'line' : chartType === ChartType.AREA ? 'area' : 'bar';

  const actions = (
    <Fragment>
      <Tooltip title={t('Type of chart displayed in this visualization (ex. line)')}>
        <CompactSelect
          trigger={triggerProps => (
            <OverlayTrigger.Button
              {...triggerProps}
              aria-label={t('Chart type')}
              icon={<IconGraph type={chartIcon} />}
              variant="transparent"
              showChevron={false}
              size="xs"
            />
          )}
          value={chartType}
          menuTitle={t('Type')}
          options={EXPLORE_CHART_TYPE_OPTIONS}
          onChange={option => setChartType(option.value)}
        />
      </Tooltip>
      <Tooltip title={t('Time interval displayed in this visualization (ex. 5m)')}>
        <CompactSelect
          trigger={triggerProps => (
            <OverlayTrigger.Button
              {...triggerProps}
              icon={<IconClock />}
              variant="transparent"
              showChevron={false}
              size="xs"
            />
          )}
          value={chartInterval}
          menuTitle={t('Interval')}
          options={intervalOptions}
          onChange={option => setSelectedInterval(option.value)}
        />
      </Tooltip>
    </Fragment>
  );

  let counts: React.ReactNode;
  if (isCountPending) {
    counts = <Placeholder width="240px" height="1lh" />;
  } else if (classifiedCounts !== undefined) {
    const {conversations, users} = classifiedCounts;
    counts = (
      <Flex gap="xs xl" wrap="wrap">
        <ClassifiedCount
          {...conversations}
          isFiltered={isFiltered}
          unit={tn(
            'classified conversation',
            'classified conversations',
            conversations.total
          )}
        />
        <ClassifiedCount
          {...users}
          isFiltered={isFiltered}
          unit={tn('user', 'users', users.total)}
        />
      </Flex>
    );
  }

  return (
    <Container height="280px">
      <Widget
        Title={<Widget.WidgetTitle title={TITLE} />}
        Actions={actions}
        revealActions="always"
        Visualization={
          <Stack gap="md" height="100%">
            {counts}
            <Stack position="relative" flex="1" minHeight="0">
              <output.Visualization
                chartType={chartType}
                classifier={classifier}
                filter={filter}
                interval={chartInterval}
                pageFilters={pageFilters}
              />
            </Stack>
          </Stack>
        }
      />
    </Container>
  );
}
