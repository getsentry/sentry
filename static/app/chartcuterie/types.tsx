import type {EChartsOption} from 'echarts';

/**
 * Defines the keys which may be passed into the chartcuterie chart rendering
 * service.
 *
 * When adding or removing from this list, please also update the
 * sentry/charts/types.py file
 */
export enum ChartType {
  SLACK_DISCOVER_TOTAL_PERIOD = 'slack:discover.totalPeriod',
  SLACK_DISCOVER_TOTAL_DAILY = 'slack:discover.totalDaily',
  SLACK_DISCOVER_TOP5_PERIOD = 'slack:discover.top5Period',
  SLACK_DISCOVER_TOP5_PERIOD_LINE = 'slack:discover.top5PeriodLine',
  SLACK_DISCOVER_TOP5_DAILY = 'slack:discover.top5Daily',
  SLACK_DISCOVER_PREVIOUS_PERIOD = 'slack:discover.previousPeriod',
  SLACK_DISCOVER_HIGHER_RESOLUTION_TOTAL_PERIOD = 'slack:discover.higherResolutionTotalPeriod',
  SLACK_DISCOVER_HIGHER_RESOLUTION_TOTAL_DAILY = 'slack:discover.higherResolutionTotalDaily',
  SLACK_DISCOVER_HIGHER_RESOLUTION_TOP5_PERIOD = 'slack:discover.higherResolutionTop5Period',
  SLACK_DISCOVER_HIGHER_RESOLUTION_TOP5_PERIOD_LINE = 'slack:discover.higherResolutionTop5PeriodLine',
  SLACK_DISCOVER_HIGHER_RESOLUTION_TOP5_DAILY = 'slack:discover.higherResolutionTop5Daily',
  SLACK_DISCOVER_HIGHER_RESOLUTION_PREVIOUS_PERIOD = 'slack:discover.higherResolutionPreviousPeriod',
  SLACK_METRIC_ALERT_EVENTS = 'slack:metricAlert.events',
  SLACK_METRIC_ALERT_SESSIONS = 'slack:metricAlert.sessions',
  SLACK_METRIC_DETECTOR_EVENTS = 'slack:metricDetector.events',
  SLACK_METRIC_DETECTOR_SESSIONS = 'slack:metricDetector.sessions',
  SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_EVENTS = 'slack:metricDetector.higherResolutionEvents',
  SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_SESSIONS = 'slack:metricDetector.higherResolutionSessions',
  SLACK_PERFORMANCE_ENDPOINT_REGRESSION = 'slack:performance.endpointRegression',
  SLACK_PERFORMANCE_FUNCTION_REGRESSION = 'slack:performance.functionRegression',
  SLACK_TIMESERIES = 'slack:timeseries',
  SLACK_DASHBOARDS_WIDGET = 'slack:dashboardsWidget',
  SLACK_HEATMAP = 'slack:heatmap',
}

/**
 * XXX(epurkhiser): These are copied directly over from chartucterie to avoid
 * installing the package, which has some system-level dependencies we would
 * prefer not to install with sentry.
 */

export type RenderOption = Omit<EChartsOption, 'animation' | 'tooltip' | 'toolbox'>;

/**
 * Describes configuration for a renderable chart style
 */
export type RenderDescriptor<D extends string = string> = {
  /**
   * Produce the echart option config for rendering the charts series. It is up
   * to the implementation to declare what data it should receive, as long as
   * it produces a valid ECharts Option config.
   */
  getOption: (data: any) => RenderOption;
  /**
   * Height of the chart in pixels
   */
  height: number;
  key: D;
  /**
   * Width of the chart in pixels
   */
  width: number;
  /**
   * An optional value that tells the echart rendered how many pixels to draw for each pixel of height and width
   * This value defaults to 1 and can be set to 2 for a higher resolution image that uses twice the number of pixels
   */
  devicePixelRatio?: number;
};

/**
 * Maps style keys to style descriptor configuration
 */
export type RenderConfig<D extends string = string> = Map<D, RenderDescriptor<D>>;

/**
 * Performs any additional initialization steps on Chartcuterie's global
 * echarts object on service start up. For example, registerMaps can
 * be called here to register any available maps to ECharts.
 */
type InitFn = (echarts: any) => void;

/**
 * The configuration object type expected to be provided to the service
 */
export type ChartcuterieConfig = {
  renderConfig: RenderConfig;
  /**
   * A string version identifier for the configuration. This may be useful for
   * validating that a chart is being rendered using a specific known
   * configuration.
   */
  version: string;
  /**
   * The optional initialization function to run when the service starts
   * or restarts due to configuration updates.
   */
  init?: InitFn;
};
