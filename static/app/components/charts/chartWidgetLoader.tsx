import {captureException, logger} from '@sentry/core';
import {useQuery} from '@tanstack/react-query';

import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import type {ReactEchartsRef} from 'sentry/types/echarts';
import {getErrorLogAttributes} from 'sentry/utils/getErrorLogAttributes';
import type {LoadableChartWidgetProps} from 'sentry/views/insights/common/components/widgets/types';
import {EVENT_GRAPH_WIDGET_ID} from 'sentry/views/issueDetails/constants';

export type ChartId = keyof typeof CHART_MAP;
interface Props extends LoadableChartWidgetProps {
  /**
   * ID of the Chart
   */
  id: ChartId;

  ref?: React.Ref<ReactEchartsRef>;
}
// We need to map the widget id to the dynamic import because we want the import paths to be statically analyzable.
const CHART_MAP = {
  [EVENT_GRAPH_WIDGET_ID]: () => import('sentry/views/issueDetails/eventGraphWidget'),
} satisfies Record<string, () => Promise<{default: React.FC<LoadableChartWidgetProps>}>>;

/**
 * Render an Insights Widget by id.
 *
 * This should be the only interface to render widgets because they
 * can be rendered outside of "Insights" (e.g. in the Releases
 * Global Drawer). In the Releases Global Drawer, we need the ability
 * to render a specific widget via URL, which we do by using the
 * widget's `id` prop. In order to maintain the id -> component
 * mapping, we will disallow importing widget components directly and
 * ensure only this component is used.
 */
export function ChartWidgetLoader(props: Props) {
  const query = useQuery<{default: React.FC<LoadableChartWidgetProps>}>({
    queryKey: [`widget-${props.id}`],
    queryFn: () => {
      if (Object.hasOwn(CHART_MAP, props.id)) {
        const importChartFn = CHART_MAP[props.id];
        if (typeof importChartFn === 'function') {
          return importChartFn();
        }
      }

      return Promise.reject(new Error(`Widget "${props.id}" not found`));
    },
  });

  if (query.isPending) {
    return <Placeholder height="100%" />;
  }

  const Component = query.data?.default;

  if (query.isError || !Component) {
    const error =
      query.error ||
      new Error(
        'Unable to import widget: widget file not found or widget not exported as default export.'
      );
    logger.error('Failed to load chart widget', getErrorLogAttributes(error));
    captureException(error);
    return <Placeholder height="100%" error={t('Error loading widget')} />;
  }

  return <Component {...props} chartRef={props.ref} />;
}
