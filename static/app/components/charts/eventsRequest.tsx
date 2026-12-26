import {PureComponent} from 'react';
import isEqual from 'lodash/isEqual';

import {toast} from '@sentry/scraps/toast';

import {doEventsRequest} from 'sentry/actionCreators/events';
import type {Client} from 'sentry/api';
import {t} from 'sentry/locale';
import type {DateString} from 'sentry/types/core';
import type {Series, SeriesDataUnit} from 'sentry/types/echarts';
import type {
  EventsStats,
  EventsStatsData,
  MultiSeriesEventsStats,
  OrganizationSummary,
} from 'sentry/types/organization';
import {defined} from 'sentry/utils/defined';
import type {AggregationOutputType, DataUnit} from 'sentry/utils/discover/fields';
import {getAggregateAlias, stripEquationPrefix} from 'sentry/utils/discover/fields';
import {DURATION_UNITS, SIZE_UNITS} from 'sentry/utils/discover/fieldUnits';
import type {DiscoverDatasets} from 'sentry/utils/discover/types';
import type {SamplingMode} from 'sentry/views/explore/hooks/useProgressiveQuery';

import {LoadingPanel} from './loadingPanel';
import {canIncludePreviousPeriod, getPreviousSeriesName} from './utils';

type TimeSeriesData = {
  allTimeseriesData?: EventsStatsData;
  comparisonTimeseriesData?: Series[];
  originalPreviousTimeseriesData?: EventsStatsData | null;
  originalTimeseriesData?: EventsStatsData;
  previousTimeseriesData?: Series[] | null;
  timeAggregatedData?: Series | Record<string, unknown>;
  timeframe?: {end: number; start: number};
  // timeseries data
  timeseriesData?: Series[];
  timeseriesResultsTypes?: Record<string, AggregationOutputType>;
  timeseriesResultsUnits?: Record<string, DataUnit>;
  timeseriesTotals?: {count: number};
  yAxis?: string | string[];
};

type LoadingStatus = {
  /**
   * Whether there was an error retrieving data
   */
  errored: boolean;
  loading: boolean;
  reloading: boolean;
  errorMessage?: string;
};

// Can hold additional data from the root an events stat object (eg. start, end, order, isMetricsData).
interface AdditionalSeriesInfo {
  isExtrapolatedData?: boolean;
  isMetricsData?: boolean;
}

export type RenderProps = LoadingStatus &
  TimeSeriesData & {
    results?: Series[]; // Chart with multiple series.
    seriesAdditionalInfo?: Record<string, AdditionalSeriesInfo>;
  };

type DefaultProps = {
  includeAllArgs: false;
  /**
   * Include data for previous period
   */
  includePrevious: boolean;
  /**
   * Interval to group results in
   *
   * e.g. 1d, 1h, 1m, 1s
   */
  interval: string;
  /**
   * number of rows to return
   */
  limit: number;
  /**
   * The query string to search events by
   */
  query: string;
  /**
   * Time delta for comparing intervals of alert metrics, in seconds
   */
  comparisonDelta?: number;
  /**
   * Absolute end date for query
   */
  end?: DateString;
  /**
   * Transform the response data to be something ingestible by charts
   */
  includeTransformedData?: boolean;
  /**
   * Relative time period for query.
   *
   * Use `start` and `end` for absolute dates.
   *
   * e.g. 24h, 7d, 30d
   */
  period?: string | null;
  /**
   * Absolute start date for query
   */
  start?: DateString;
};

type EventsRequestPartialProps = {
  /**
   * API client instance
   */
  api: Client;
  children: (renderProps: RenderProps) => React.ReactNode;
  organization: OrganizationSummary;
  /**
   * Whether or not to include the last partial bucket. This happens for example when the
   * current time is 11:26 and the last bucket ranges from 11:25-11:30. This means that
   * the last bucket contains 1 minute worth of data while the rest contains 5 minutes.
   *
   * This flag indicates whether or not this last bucket should be included in the result.
   */
  partial: boolean;
  /**
   * Discover needs confirmation to run >30 day >10 project queries,
   * optional and when not passed confirmation is not required.
   */
  confirmedQuery?: boolean;
  /**
   * Name used for display current series dataset tooltip
   */
  currentSeriesNames?: string[];
  /**
   * Optional callback to further process raw events request response data
   */
  dataLoadedCallback?: (any: EventsStats | MultiSeriesEventsStats | null) => void;
  /**
   * Specify the dataset to query from. Defaults to discover.
   */
  dataset?: DiscoverDatasets;
  /**
   * List of environments to query
   */
  environment?: readonly string[];
  /**
   * Is query out of retention
   */
  expired?: boolean;
  /**
   * The extrapolation mode to apply to the EAP
   */
  extrapolationMode?: string;
  /**
   * List of fields to group with when doing a topEvents request.
   */
  field?: string[];
  /**
   * Allows overriding the pathname.
   */
  generatePathname?: (org: OrganizationSummary) => string;
  /**
   * Hide error toast (used for pages which also query discover). Stops error appearing as a toast.
   */
  hideError?: boolean;
  /**
   * Initial loading state
   */
  loading?: boolean;
  /**
   * Query name used for displaying error toast if it is out of retention
   */
  name?: string;
  /**
   * A way to control error if error handling is not owned by the toast.
   */
  onError?: (error: string) => void;
  /**
   * How to order results when getting top events.
   */
  orderby?: string;
  previousSeriesNames?: string[];
  /**
   * List of project ids to query
   */
  project?: readonly number[];
  /**
   * Extra query parameters to be added.
   */
  queryExtras?: Record<string, string | boolean | number>;
  /**
   * A unique name for what's triggering this request, see organization_events_stats for an allowlist
   */
  referrer?: string;
  /**
   * Sample rate used for data extrapolation in OnDemandMetricsRequest
   */
  sampleRate?: number;
  /**
   * The type of sampling mode used for EAP dataset requests
   */
  sampling?: SamplingMode;
  /**
   * Should loading be shown.
   */
  showLoading?: boolean;
  /**
   * List of team ids to query
   */
  team?: Readonly<string | string[]>;
  /**
   * The number of top results to get. When set a multi-series result will be returned
   * in the `results` child render function.
   */
  topEvents?: number;
  /**
   * Whether or not to use on demand metrics
   * This is a temporary flag to allow us to test on demand metrics
   */
  useOnDemandMetrics?: boolean;
  /**
   * The yAxis being plotted. If multiple yAxis are requested,
   * the child render function will be called with `results`
   */
  yAxis?: string | string[];
};

interface EventsRequestPropsWithTimeAggregation
  extends DefaultProps, EventsRequestPartialProps {
  includeTimeAggregation: true;
  timeAggregationSeriesName: string;
}

interface EventsRequestPropsWithoutTimeAggregation
  extends DefaultProps, EventsRequestPartialProps {
  includeTimeAggregation?: false;
  timeAggregationSeriesName?: undefined;
}

export type EventsRequestProps =
  | EventsRequestPropsWithTimeAggregation
  | EventsRequestPropsWithoutTimeAggregation;

type EventsRequestState = {
  errored: boolean;
  fetchedWithPrevious: boolean;
  reloading: boolean;
  timeseriesData: null | EventsStats | MultiSeriesEventsStats;
  errorMessage?: string;
};

const propNamesToIgnore = [
  'api',
  'children',
  'organization',
  'loading',
  'generatePathname',
];
const omitIgnoredProps = (props: EventsRequestProps) =>
  Object.fromEntries(
    Object.entries(props).filter(([key]) => !propNamesToIgnore.includes(key))
  );

export class EventsRequest extends PureComponent<EventsRequestProps, EventsRequestState> {
  static defaultProps: DefaultProps = {
    period: undefined,
    start: null,
    end: null,
    interval: '1d',
    comparisonDelta: undefined,
    limit: 15,
    query: '',
    includeAllArgs: false,
    includePrevious: true,
    includeTransformedData: true,
  };

  state: EventsRequestState = {
    reloading: !!this.props.loading,
    errored: false,
    timeseriesData: null,
    fetchedWithPrevious: false,
  };

  componentDidMount() {
    this.fetchData();
  }

  componentDidUpdate(prevProps: EventsRequestProps) {
    if (isEqual(omitIgnoredProps(prevProps), omitIgnoredProps(this.props))) {
      return;
    }
    this.fetchData();
  }

  componentWillUnmount() {
    this.unmounting = true;
  }

  private unmounting = false;

  fetchData = async () => {
    const {api, confirmedQuery, onError, expired, name, hideError, ...props} = this.props;
    let timeseriesData: EventsStats | MultiSeriesEventsStats | null = null;

    if (confirmedQuery === false) {
      return;
    }

    this.setState(state => ({
      reloading: state.timeseriesData !== null,
      errored: false,
      errorMessage: undefined,
    }));

    let errorMessage: any;
    if (expired) {
      errorMessage = t(
        '%s has an invalid date range. Please try a more recent date range.',
        name
      );
      toast.error(errorMessage);

      this.setState({errored: true, errorMessage});
    } else {
      try {
        api.clear();
        timeseriesData = await doEventsRequest<false>(api, props);
      } catch (resp: any) {
        if (typeof resp?.responseJSON?.detail === 'string') {
          errorMessage = resp.responseJSON.detail;
        } else {
          errorMessage = t('Error loading chart data');
        }
        if (!hideError) {
          toast.error(errorMessage);
        }
        if (onError) {
          onError(errorMessage);
        }
        this.setState({errored: true, errorMessage});
      }
    }

    if (this.unmounting) {
      return;
    }

    this.setState({
      reloading: false,
      timeseriesData,
      fetchedWithPrevious: props.includePrevious,
    });
    if (props.dataLoadedCallback) {
      props.dataLoadedCallback(timeseriesData);
    }
  };

  /**
   * Retrieves dataset for the current period (since data can potentially
   * contain previous period's data), as well as the previous period if
   * possible.
   *
   * Returns `null` if data does not exist
   */
  getData = (
    data: EventsStatsData = []
  ): {current: EventsStatsData; previous: EventsStatsData | null} => {
    const {fetchedWithPrevious} = this.state;
    const {period, includePrevious} = this.props;

    const hasPreviousPeriod =
      fetchedWithPrevious || canIncludePreviousPeriod(includePrevious, period);
    // Take the floor just in case, but data should always be divisible by 2
    const dataMiddleIndex = Math.floor(data.length / 2);
    return {
      current: hasPreviousPeriod ? data.slice(dataMiddleIndex) : data,
      previous: hasPreviousPeriod ? data.slice(0, dataMiddleIndex) : null,
    };
  };

  // This aggregates all values per `timestamp`
  calculateTotalsPerTimestamp(
    data: EventsStatsData,
    getName: (
      timestamp: number,
      countArray: Array<{count: number}>,
      i: number
    ) => number = timestamp => timestamp * 1000
  ): SeriesDataUnit[] {
    return data.map(([timestamp, countArray], i) => ({
      name: getName(timestamp, countArray, i),
      value: countArray.reduce((acc, {count}) => acc + count, 0),
    }));
  }

  /**
   * Get previous period data, but transform timestamps so that data fits unto
   * the current period's data axis
   */
  transformPreviousPeriodData(
    current: EventsStatsData,
    previous: EventsStatsData | null,
    seriesName?: string
  ): Series | null {
    // Need the current period data array so we can take the timestamp
    // so we can be sure the data lines up
    if (!previous) {
      return null;
    }

    return {
      seriesName: seriesName ?? 'Previous',
      data: this.calculateTotalsPerTimestamp(
        previous,
        (_timestamp, _countArray, i) => current[i]![0] * 1000
      ),
      stack: 'previous',
    };
  }

  /**
   * Aggregate all counts for each time stamp
   */
  transformAggregatedTimeseries(data: EventsStatsData, seriesName = ''): Series {
    return {seriesName, data: this.calculateTotalsPerTimestamp(data)};
  }

  processData(response: EventsStats, seriesIndex = 0, seriesName?: string) {
    const {data, isMetricsData, totals, meta, isExtrapolatedData} = response;
    const {
      includeTransformedData,
      includeTimeAggregation,
      timeAggregationSeriesName,
      currentSeriesNames,
      previousSeriesNames,
      comparisonDelta,
    } = this.props;
    const {current, previous} = this.getData(data);
    const transformedData = includeTransformedData
      ? transformTimeseriesData(
          current,
          meta,
          seriesName ?? currentSeriesNames?.[seriesIndex]
        )
      : [];
    const transformedComparisonData =
      includeTransformedData && comparisonDelta
        ? transformComparisonTimeseriesData(current)
        : [];
    const previousData = includeTransformedData
      ? this.transformPreviousPeriodData(
          current,
          previous,
          (seriesName ? getPreviousSeriesName(seriesName) : undefined) ??
            previousSeriesNames?.[seriesIndex]
        )
      : null;
    const timeAggregatedData = includeTimeAggregation
      ? this.transformAggregatedTimeseries(current, timeAggregationSeriesName || '')
      : {};
    const timeframe =
      response.start && response.end
        ? previous
          ? {
              // Find the midpoint of start & end since previous includes 2x data
              start: (response.start + response.end) * 500,
              end: response.end * 1000,
            }
          : {start: response.start * 1000, end: response.end * 1000}
        : undefined;

    const processedData = {
      data: transformedData,
      comparisonData: transformedComparisonData,
      allData: data,
      originalData: current,
      totals,
      isMetricsData,
      originalPreviousData: previous,
      previousData,
      timeAggregatedData,
      timeframe,
      isExtrapolatedData,
    };

    return processedData;
  }

  render() {
    const {children, showLoading, ...props} = this.props;
    const {topEvents, yAxis} = this.props;
    const {timeseriesData, reloading, errored, errorMessage} = this.state;
    // Is "loading" if data is null
    const loading = this.props.loading || timeseriesData === null;

    if (showLoading && loading) {
      return <LoadingPanel data-test-id="events-request-loading" />;
    }
    if (isMultiSeriesResponse(timeseriesData, defined(topEvents))) {
      // Convert multi-series results into chartable series. Multi series results
      // are created when multiple yAxis are used or a topEvents request is made.
      // Convert the timeseries data into a multi-series result set.
      // As the server will have replied with a map like:
      // {[titleString: string]: EventsStats}
      let timeframe: {end: number; start: number} | undefined;
      const seriesAdditionalInfo: Record<string, AdditionalSeriesInfo> = {};
      const sortedTimeseriesData = Object.keys(timeseriesData)
        .map(
          (
            seriesName: string,
            index: number
          ): [number, Series, Series | null, AdditionalSeriesInfo] => {
            const seriesData = timeseriesData[seriesName]!;
            const processedData = this.processData(
              seriesData,
              index,
              stripEquationPrefix(seriesName)
            );
            if (!timeframe) {
              timeframe = processedData.timeframe;
            }
            if (processedData.isMetricsData) {
              seriesAdditionalInfo[seriesName] = {
                isMetricsData: processedData.isMetricsData,
              };
            }
            return [
              seriesData.order || 0,
              processedData.data[0]!,
              processedData.previousData,
              {isMetricsData: processedData.isMetricsData},
            ];
          }
        )
        .sort((a, b) => a[0] - b[0]);
      const timeseriesResultsTypes: Record<string, AggregationOutputType> = {};
      const timeseriesResultsUnits: Record<string, DataUnit> = {};
      Object.keys(timeseriesData).forEach(key => {
        const alias = getAggregateAlias(key);
        const fieldsMeta =
          timeseriesData[key]!.meta?.fields?.[key] ??
          timeseriesData[key]!.meta?.fields?.[alias];
        if (fieldsMeta) {
          timeseriesResultsTypes[key] = fieldsMeta;
        }
        const unitsMeta = timeseriesData[key]!.meta?.units?.[alias];
        if (unitsMeta) {
          timeseriesResultsUnits[key] = unitsMeta as DataUnit;
        }
      });
      const results: Series[] = sortedTimeseriesData.map(item => {
        return item[1];
      });
      const previousTimeseriesData = sortedTimeseriesData.some(item => item[2] === null)
        ? undefined
        : sortedTimeseriesData.map(item => {
            return item[2]!;
          });

      return children({
        loading,
        reloading,
        errored,
        errorMessage,
        results,
        timeframe,
        previousTimeseriesData,
        seriesAdditionalInfo,
        timeseriesResultsTypes,
        timeseriesResultsUnits,
        // sometimes we want to reference props that were given to EventsRequest
        ...props,
      });
    }
    if (timeseriesData) {
      const yAxisKey = yAxis && (typeof yAxis === 'string' ? yAxis : yAxis[0]);
      const yAxisFieldType =
        yAxisKey &&
        (timeseriesData.meta?.fields[getAggregateAlias(yAxisKey)] ||
          timeseriesData.meta?.fields[yAxisKey]);
      const timeseriesResultsTypes = yAxisFieldType
        ? {[yAxisKey]: yAxisFieldType}
        : undefined;
      const yAxisAlias = yAxisKey && getAggregateAlias(yAxisKey);
      const yAxisUnit =
        yAxisAlias &&
        (timeseriesData.meta?.units?.[yAxisAlias] ??
          timeseriesData.meta?.units?.[yAxisKey]);
      const timeseriesResultsUnits =
        yAxisKey && yAxisUnit ? {[yAxisKey]: yAxisUnit as DataUnit} : undefined;
      const {
        data: transformedTimeseriesData,
        comparisonData: transformedComparisonTimeseriesData,
        allData: allTimeseriesData,
        originalData: originalTimeseriesData,
        totals: timeseriesTotals,
        originalPreviousData: originalPreviousTimeseriesData,
        previousData: previousTimeseriesData,
        timeAggregatedData,
        timeframe,
        isMetricsData,
        isExtrapolatedData,
      } = this.processData(timeseriesData);

      const seriesAdditionalInfo = {
        [this.props.currentSeriesNames?.[0] ?? 'current']: {
          isMetricsData,
          isExtrapolatedData,
        },
      };

      return children({
        loading,
        reloading,
        errored,
        errorMessage,
        // meta data,
        seriesAdditionalInfo,
        // timeseries data
        timeseriesData: transformedTimeseriesData,
        comparisonTimeseriesData: transformedComparisonTimeseriesData,
        allTimeseriesData,
        originalTimeseriesData,
        timeseriesTotals,
        originalPreviousTimeseriesData,
        previousTimeseriesData: previousTimeseriesData
          ? [previousTimeseriesData]
          : previousTimeseriesData,
        timeAggregatedData,
        timeframe,
        timeseriesResultsTypes,
        timeseriesResultsUnits,
        // sometimes we want to reference props that were given to EventsRequest
        ...props,
      });
    }
    return children({loading, reloading, errored, errorMessage, ...props});
  }
}

/**
 * Whether the response is keyed by series name rather than a single series.
 *
 * The shared `isMultiSeriesEventsStats` guard is stricter: it rejects any
 * response with a `data` key and requires every value to be a series. A top
 * events response can have a group named `data` or `totals`, so for top events
 * anything that isn't a single series with `start` and `end` is multi-series.
 */
function isMultiSeriesResponse(
  data: EventsStats | MultiSeriesEventsStats | null,
  isTopN: boolean
): data is MultiSeriesEventsStats {
  if (!defined(data)) {
    return false;
  }
  if (data.data === undefined && data.totals === undefined) {
    return true;
  }
  const isSingleSeries =
    (defined(data.data) || defined(data.totals)) &&
    defined(data.start) &&
    defined(data.end);
  return isTopN && !isSingleSeries;
}

/**
 * Transforms query response into timeseries data to be used in a chart
 */
function transformTimeseriesData(
  data: EventsStatsData,
  meta: EventsStats['meta'],
  seriesName?: string
): Series[] {
  let scale = 1;
  if (seriesName) {
    const unit =
      meta?.units?.[seriesName] ?? meta?.units?.[getAggregateAlias(seriesName)];
    // Scale series values to milliseconds or bytes depending on units from meta
    scale =
      ((unit &&
        (DURATION_UNITS[unit as keyof typeof DURATION_UNITS] ??
          SIZE_UNITS[unit as keyof typeof SIZE_UNITS])) as number) ?? 1;
  }

  return [
    {
      seriesName: seriesName || 'Current',
      data: data.map(([timestamp, countsForTimestamp]) => ({
        name: timestamp * 1000,
        value: countsForTimestamp.reduce((acc, {count}) => acc + count, 0) * scale,
      })),
    },
  ];
}

/**
 * Transforms comparisonCount in query response into timeseries data to be used in a comparison chart for change alerts
 */
function transformComparisonTimeseriesData(data: EventsStatsData): Series[] {
  return [
    {
      seriesName: 'comparisonCount()',
      data: data.map(([timestamp, countsForTimestamp]) => ({
        name: timestamp * 1000,
        value: countsForTimestamp.reduce(
          (acc, {comparisonCount}) => acc + (comparisonCount ?? 0),
          0
        ),
      })),
    },
  ];
}
