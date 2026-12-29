import {Fragment, useCallback, useRef, useState} from 'react';
import styled from '@emotion/styled';
import {IconWarning} from '@sentry/icons/warning';

import {Container, Flex} from '@sentry/scraps/layout';

import {ErrorPanel} from 'sentry/components/charts/errorPanel';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Placeholder} from 'sentry/components/placeholder';
import type {Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {MEPDataProvider} from 'sentry/utils/performance/contexts/metricsEnhancedPerformanceDataContext';
import {useApi} from 'sentry/utils/useApi';
import type {
  GenericPerformanceWidgetProps,
  WidgetDataConstraint,
  WidgetDataProps,
  WidgetDataResult,
  WidgetPropUnion,
} from 'sentry/views/performance/landing/widgets/types';
import type {PerformanceWidgetSetting} from 'sentry/views/performance/landing/widgets/widgetDefinitions';

import {DataStateSwitch} from './dataStateSwitch';
import {
  PERFORMANCE_WIDGET_CONTAINERS,
  type PerformanceWidgetContainerTypes,
} from './performanceWidgetContainer';
import {QueryHandler} from './queryHandler';
import {WidgetHeader} from './widgetHeader';

// Generic performance widget for type T, where T defines all the data contained in the widget.
export function GenericPerformanceWidget<T extends WidgetDataConstraint>(
  props: WidgetPropUnion<T>
) {
  // Use object keyed to chart setting so switching between charts of a similar type doesn't retain data with query components still having inflight requests.
  const [allWidgetData, setWidgetData] = useState<Record<string, T>>({});
  const widgetData = allWidgetData[props.chartSetting] ?? ({} as T);
  const widgetDataRef = useRef(widgetData);

  const setWidgetDataForKey = useCallback(
    (dataKey: string, result?: WidgetDataResult) => {
      const _widgetData = widgetDataRef.current;
      const newWidgetData = {..._widgetData, [dataKey]: result};
      widgetDataRef.current = newWidgetData;
      // oxlint-disable-next-line react/memo-dependencies
      setWidgetData({[props.chartSetting]: newWidgetData});
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [allWidgetData, setWidgetData]
  );
  const removeWidgetDataForKey = useCallback(
    (dataKey: string) => {
      const _widgetData = widgetDataRef.current;
      const newWidgetData = {..._widgetData};
      delete newWidgetData[dataKey];
      widgetDataRef.current = newWidgetData;
      // oxlint-disable-next-line react/memo-dependencies
      setWidgetData({[props.chartSetting]: newWidgetData});
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [allWidgetData, setWidgetData]
  );
  const widgetProps = {widgetData, setWidgetDataForKey, removeWidgetDataForKey};

  const queries = Object.entries(props.Queries).map(([key, definition]) => ({
    ...definition,
    queryKey: key,
  }));

  const api = useApi();

  const totalHeight = props.Visualizations.reduce((acc, curr) => acc + curr.height, 0);

  return (
    <Fragment>
      <MEPDataProvider chartSetting={props.chartSetting}>
        <QueryHandler
          eventView={props.eventView}
          widgetData={widgetData}
          setWidgetDataForKey={setWidgetDataForKey}
          removeWidgetDataForKey={removeWidgetDataForKey}
          queryProps={props}
          queries={queries}
          api={api}
        />
        <DataDisplay<T>
          chartHeight={200}
          containerType="panel"
          {...props}
          {...widgetProps}
          totalHeight={totalHeight}
        />
      </MEPDataProvider>
    </Fragment>
  );
}

function trackDataComponentClicks(
  chartSetting: PerformanceWidgetSetting,
  organization: Organization
) {
  trackAnalytics('performance_views.landingv3.widget.interaction', {
    organization,
    widget_type: chartSetting,
  });
}

function DataDisplay<T extends WidgetDataConstraint>(
  props: GenericPerformanceWidgetProps<T> &
    WidgetDataProps<T> & {
      containerType: PerformanceWidgetContainerTypes;
      totalHeight: number;
    }
) {
  const {Visualizations, chartHeight, totalHeight, containerType, EmptyComponent} = props;

  const WidgetContainer = PERFORMANCE_WIDGET_CONTAINERS[containerType];

  const numberKeys = Object.keys(props.Queries).length;
  const missingDataKeys = Object.values(props.widgetData).length !== numberKeys;
  const hasData =
    !missingDataKeys && Object.values(props.widgetData).every(d => !d || d.hasData);
  const isLoading = Object.values(props.widgetData).some(d => !d || d.isLoading);
  const isErrored =
    !missingDataKeys && Object.values(props.widgetData).some(d => d?.isErrored);

  return (
    <WidgetContainer data-test-id="performance-widget-container">
      <Container paddingLeft="xl" paddingRight="xl">
        <WidgetHeader<T> {...props} />
      </Container>
      <DataStateSwitch
        isLoading={isLoading}
        isErrored={isErrored}
        hasData={hasData}
        errorComponent={<DefaultErrorComponent height={totalHeight} />}
        dataComponents={Visualizations.map((Visualization, index) => (
          <Container
            key={index}
            height="100%"
            paddingLeft={Visualization.noPadding ? undefined : 'xl'}
            paddingRight={Visualization.noPadding ? undefined : 'xl'}
            paddingBottom={Visualization.bottomPadding ? 'md' : undefined}
            data-test-id="widget-state-has-data"
            onClick={() =>
              trackDataComponentClicks(props.chartSetting, props.organization)
            }
          >
            <Visualization.component
              grid={defaultGrid}
              queryFields={Visualization.fields}
              widgetData={props.widgetData}
              height={chartHeight}
            />
          </Container>
        ))}
        loadingComponent={
          <Flex align="center" justify="center" height={`${totalHeight}px`}>
            <StyledLoadingIndicator size={40} />
          </Flex>
        }
        emptyComponent={
          EmptyComponent ? (
            <EmptyComponent />
          ) : (
            <PerformanceWidgetPlaceholder height={`${totalHeight}px`} />
          )
        }
      />
    </WidgetContainer>
  );
}

function DefaultErrorComponent(props: {height: number}) {
  return (
    <ErrorPanelWithMinHeight
      data-test-id="widget-state-is-errored"
      minHeight={`${props.height}px`}
    >
      <IconWarning variant="muted" size="lg" />
    </ErrorPanelWithMinHeight>
  );
}

const defaultGrid = {left: 0, right: 0, top: '16px', bottom: '8px'};

const ErrorPanelWithMinHeight = styled(ErrorPanel)<{minHeight: string}>`
  min-height: ${p => p.minHeight};
`;

const PerformanceWidgetPlaceholder = styled(Placeholder)`
  border-color: transparent;
  border-bottom-right-radius: inherit;
  border-bottom-left-radius: inherit;
`;

const StyledLoadingIndicator = styled(LoadingIndicator)`
  margin: 0;
`;
