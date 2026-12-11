import {useCallback, useEffect, useRef} from 'react';
import type {
  DataZoomComponentOption,
  ECharts,
  ToolboxComponentOption,
  XAXisComponentOption,
} from 'echarts';
import isEqual from 'lodash/isEqual';
import moment, {type MomentInput} from 'moment-timezone';
import {parseAsString, useQueryStates, type Values} from 'nuqs';

import {updateDateTime} from 'sentry/components/pageFilters/actions';
import type {DateString} from 'sentry/types/core';
import type {
  EChartChartReadyHandler,
  EChartDataZoomHandler,
  EChartFinishedHandler,
  EChartRestoreHandler,
} from 'sentry/types/echarts';
import {getUtcDateString, getUtcToLocalDateObject} from 'sentry/utils/dates';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';

import {dataZoomInside} from './components/dataZoomInside';
import {getToolBox} from './components/toolBox';
import {CHART_ZOOM_MERGE_OPTIONS} from './chartZoomConfig';
import {activateZoomAreaSelect} from './utils';

const getDate = (date: MomentInput) =>
  date ? moment.utc(date).format(moment.HTML5_FMT.DATETIME_LOCAL_SECONDS) : null;

const pageDateParsers = {
  pageEnd: parseAsString,
  pageStart: parseAsString,
  pageStatsPeriod: parseAsString,
};

type PageDate = Values<typeof pageDateParsers>;

type Period = {end: DateString; period: string | null; start: DateString};

type HistoryPeriod = Omit<Period, 'period'> & {period: string | null | undefined};

type ZoomPropKeys =
  | 'period'
  | 'xAxis'
  | 'onChartReady'
  | 'onDataZoom'
  | 'onRestore'
  | 'onFinished';

export interface ZoomRenderProps extends Pick<Props, ZoomPropKeys> {
  dataZoom?: DataZoomComponentOption[];
  end?: Date;
  isGroupedByDate?: boolean;
  notMerge?: boolean;
  replaceMerge?: string[];
  showTimeInTooltip?: boolean;
  start?: Date;
  toolBox?: ToolboxComponentOption;
  utc?: boolean;
}

type Props = {
  children: (props: ZoomRenderProps) => React.ReactNode;
  disabled?: boolean;
  end?: DateString;
  onChartReady?: EChartChartReadyHandler;
  onDataZoom?: EChartDataZoomHandler;
  onFinished?: EChartFinishedHandler;
  onRestore?: EChartRestoreHandler;
  onZoom?: (period: Period) => void;
  period?: string | null;
  saveOnZoom?: boolean;
  start?: DateString;
  usePageDate?: boolean;
  utc?: boolean | null;
  xAxis?: XAXisComponentOption;
  xAxisIndex?: number | number[];
};

type ZoomHandlerOptions = Pick<
  Props,
  | 'disabled'
  | 'end'
  | 'onChartReady'
  | 'onDataZoom'
  | 'onFinished'
  | 'onRestore'
  | 'onZoom'
  | 'period'
  | 'saveOnZoom'
  | 'start'
  | 'usePageDate'
>;

function useZoomHandlers({
  disabled,
  end,
  onChartReady,
  onDataZoom,
  onFinished,
  onRestore,
  onZoom,
  period,
  saveOnZoom,
  start,
  usePageDate,
}: ZoomHandlerOptions) {
  const navigate = useNavigate();
  const location = useLocation();
  const [pageDate, setPageDate] = useQueryStates(pageDateParsers, {history: 'push'});

  const chartRef = useRef<ECharts | undefined>(undefined);
  const chartDomRef = useRef<HTMLElement | undefined>(undefined);
  const isCancellingZoomRef = useRef(false);
  const bodyListenersRef = useRef<AbortController | null>(null);
  // Zoom history
  const historyRef = useRef<HistoryPeriod[]>([]);
  // Current period, used for zoom history
  const currentPeriodRef = useRef<HistoryPeriod>({
    period,
    start: getDate(start),
    end: getDate(end),
  });

  // Keep the current period in sync with props for use in zoom history
  useEffect(() => {
    if (disabled) {
      return;
    }
    currentPeriodRef.current = {period, start: getDate(start), end: getDate(end)};
  });

  const handleKeyDown = useCallback((evt: KeyboardEvent) => {
    if (!chartRef.current) {
      return;
    }

    // This handler only exists if mouse down was caught inside the chart.
    // Therefore, no need to check any other state.
    if (evt.key === 'Escape') {
      evt.stopPropagation();
      // Mark the component as currently cancelling a zoom selection. This allows
      // us to prevent "restore" handlers from running
      isCancellingZoomRef.current = true;

      // "restore" removes the current chart zoom selection
      chartRef.current.dispatchAction({type: 'restore'});
    }
  }, []);

  const handleMouseDown = useCallback(() => {
    // Register `mouseup` and `keydown` listeners on mouse down, and remove
    // them on mouse up. This ensures that there is only one live listener at
    // a time regardless of how many charts are rendered. NOTE: It's
    // important to set `capture: true` in the `"keydown"` handler
    // otherwise the Escape will close whatever modal or panel the
    // chart is in. Those elements register their handlers _earlier_.
    bodyListenersRef.current?.abort();
    const controller = new AbortController();
    bodyListenersRef.current = controller;
    document.body.addEventListener('mouseup', () => controller.abort(), {
      signal: controller.signal,
    });
    document.body.addEventListener('keydown', handleKeyDown, {
      capture: true,
      signal: controller.signal,
    });
  }, [handleKeyDown]);

  useEffect(() => {
    return () => {
      bodyListenersRef.current?.abort();
      chartDomRef.current?.removeEventListener('mousedown', handleMouseDown);
    };
  }, [handleMouseDown]);

  /**
   * Sets the new period due to a zoom related action
   *
   * Saves the current period so that we can control URL state when
   * zoom history is being manipulated by the chart controls.
   */
  const setPeriod = (
    {
      period: newPeriod,
      start: newStart,
      end: newEnd,
    }: {end: MomentInput; period: string | null | undefined; start: MomentInput},
    saveHistory = false
  ) => {
    const startFormatted = getDate(newStart);
    const endFormatted = getDate(newEnd);

    // Save period so that we can revert back to it when using echarts "back" navigation
    if (saveHistory) {
      historyRef.current.push(currentPeriodRef.current);
    }

    // Callback to let parent component know zoom has changed
    // This is required for some more perceived responsiveness since
    // we delay updating URL state so that chart animation can finish
    //
    // Parent container can use this to change into a loading state before
    // URL parameters are changed
    onZoom?.({period: newPeriod ?? null, start: startFormatted, end: endFormatted});

    if (usePageDate) {
      const newPageDate: PageDate = {
        pageEnd: newEnd ? getUtcDateString(newEnd) : null,
        pageStart: newStart ? getUtcDateString(newStart) : null,
        pageStatsPeriod: newPeriod ?? null,
      };

      // nuqs pushes a history entry even when the values are unchanged.
      if (!isEqual(newPageDate, pageDate)) {
        setPageDate(newPageDate);
      }
    } else {
      updateDateTime(
        {
          period: newPeriod,
          start: startFormatted
            ? getUtcToLocalDateObject(startFormatted)
            : startFormatted,
          end: endFormatted ? getUtcToLocalDateObject(endFormatted) : endFormatted,
        },
        location,
        navigate,
        {save: saveOnZoom}
      );
    }

    currentPeriodRef.current = {
      period: newPeriod,
      start: startFormatted,
      end: endFormatted,
    };
  };

  /**
   * Enable zoom immediately instead of having to toggle to zoom
   */
  const handleChartReady = (chart: ECharts) => {
    onChartReady?.(chart);

    chartRef.current = chart;
    chartDomRef.current = chart.getDom();

    chartDomRef.current.addEventListener('mousedown', handleMouseDown);
  };

  /**
   * Restores the chart to initial viewport/zoom level
   *
   * Updates URL state to reflect initial params
   */
  const handleZoomRestore = (evt: any, chart: any) => {
    if (isCancellingZoomRef.current) {
      // If this restore is caused by a zoom cancel, do not run handlers!
      // The regular handler restores to the earliest point in the zoom history
      // and we do not want that. We want to cancel the selection and do nothing
      // else. Reset `isCancellingZoom` here in case the dispatch was async
      isCancellingZoomRef.current = false;
      return;
    }

    if (!historyRef.current.length) {
      return;
    }

    setPeriod(historyRef.current[0]!);

    // reset history
    historyRef.current = [];

    onRestore?.(evt, chart);
  };

  const handleDataZoom = (evt: any, chart: any) => {
    const model = chart.getModel();
    const {startValue, endValue} = model._payload.batch[0];

    // if `rangeStart` and `rangeEnd` are null, then we are going back
    if (startValue === null && endValue === null) {
      const previousPeriod = historyRef.current.pop();

      if (!previousPeriod) {
        return;
      }

      setPeriod(previousPeriod);
    } else {
      setPeriod(
        {period: null, start: moment.utc(startValue), end: moment.utc(endValue)},
        true
      );
    }

    onDataZoom?.(evt, chart);
  };

  /**
   * Chart event when *any* rendering+animation finishes
   */
  const handleChartFinished = (_props: any, chart: any) => {
    activateZoomAreaSelect(chart);

    if (typeof onFinished === 'function') {
      onFinished(_props, chart);
    }
  };

  return {handleChartFinished, handleChartReady, handleDataZoom, handleZoomRestore};
}

/**
 * This is a very opinionated component that takes a render prop through `children`. It
 * will provide props to be passed to `BaseChart` to enable support of zooming without
 * eCharts' clunky zoom toolboxes.
 *
 * This also is very tightly coupled with the Global Selection Header. We can make it more
 * generic if need be in the future.
 *
 * @deprecated use useChartZoom instead
 */
export function ChartZoom({
  utc: _utc,
  start: _start,
  end: _end,
  disabled,
  children,
  xAxisIndex,
  onZoom,
  onRestore,
  onChartReady,
  onDataZoom,
  onFinished,
  period,
  saveOnZoom,
  usePageDate,
  ...props
}: Props) {
  const {handleChartFinished, handleChartReady, handleDataZoom, handleZoomRestore} =
    useZoomHandlers({
      disabled,
      end: _end,
      onChartReady,
      onDataZoom,
      onFinished,
      onRestore,
      onZoom,
      period,
      saveOnZoom,
      start: _start,
      usePageDate,
    });

  const utc = _utc ?? undefined;
  const start = _start ? getUtcToLocalDateObject(_start) : undefined;
  const end = _end ? getUtcToLocalDateObject(_end) : undefined;

  if (disabled) {
    return children({utc, start, end, period, ...CHART_ZOOM_MERGE_OPTIONS, ...props});
  }

  return children({
    ...props,
    period,
    ...CHART_ZOOM_MERGE_OPTIONS,
    onChartReady: handleChartReady,
    utc,
    start,
    end,
    dataZoom: dataZoomInside({xAxisIndex}),
    showTimeInTooltip: true,
    toolBox: getToolBox(
      {},
      {
        dataZoom: {
          title: {zoom: '', back: ''},
          iconStyle: {borderWidth: 0, color: 'transparent', opacity: 0},
        },
      }
    ),
    onDataZoom: handleDataZoom,
    onFinished: handleChartFinished,
    onRestore: handleZoomRestore,
  });
}
