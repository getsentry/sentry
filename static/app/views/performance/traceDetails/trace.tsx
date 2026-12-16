import type React from 'react';
import {
  Fragment,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import {css, useTheme, type Theme} from '@emotion/react';
import styled from '@emotion/styled';
import {useStore} from 'zustand';

import {Tooltip} from '@sentry/scraps/tooltip';

import {ConfigStore} from 'sentry/stores/configStore';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {formatTraceDuration} from 'sentry/utils/duration/formatTraceDuration';
import {VITAL_DETAILS} from 'sentry/utils/performance/vitals/constants';
import {replayPlayerTimestampEmitter} from 'sentry/utils/replays/replayPlayerTimestampEmitter';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {
  getFormattedDuration,
  WEB_VITALS_METERS_CONFIG,
} from 'sentry/views/insights/browser/webVitals/components/webVitalMeters';
import type {WebVitals} from 'sentry/views/insights/browser/webVitals/types';
import {
  scoreToStatus,
  STATUS_TEXT,
} from 'sentry/views/insights/browser/webVitals/utils/scoreToStatus';

import {CLOCK_DRIFT_ICON_GAP_PX} from './traceModels/clockDriftCorrection';
import {TraceTree} from './traceModels/traceTree';
import type {BaseNode} from './traceModels/traceTreeNode/baseNode';
import type {TraceEvents, TraceScheduler} from './traceRenderers/traceScheduler';
import {
  useVirtualizedList,
  type VirtualizedRow,
} from './traceRenderers/traceVirtualizedList';
import {
  CLOCK_DRIFT_CONNECTOR_FADE_PX,
  type TraceTimeCompressionManagerOptions,
  type VirtualizedViewManager,
} from './traceRenderers/virtualizedViewManager';
import {TraceLoadingRow} from './traceRow/traceLoadingRow';
import {
  TRACE_CHILDREN_COUNT_WRAPPER_CLASSNAME,
  TRACE_CHILDREN_COUNT_WRAPPER_ORPHANED_CLASSNAME,
  TRACE_RIGHT_COLUMN_EVEN_CLASSNAME,
  TRACE_RIGHT_COLUMN_ODD_CLASSNAME,
  type TraceRowProps,
} from './traceRow/traceRow';
import {
  getRovingIndexActionFromDOMEvent,
  type RovingTabIndexUserActions,
} from './traceState/traceRovingTabIndex';
import {useTraceState, useTraceStateDispatch} from './traceState/traceStateProvider';
import {CollapsedGapMarkers} from './collapsedGapMarkers';
import {isLinkedTraceNode} from './traceGuards';
import {
  TracePinnedAttributeCell,
  TracePinnedAttributeHeader,
  TraceAttributeDivider,
  usePinnedAttribute,
} from './tracePinnedAttribute';

const traceIssueIconBackgroundStyles = css`
  &.info {
    background-color: var(--info);
  }
  &.warning {
    background-color: var(--warning);
  }
  &.debug {
    background-color: var(--debug);
  }
  &.error,
  &.fatal {
    background-color: var(--error);
  }
  &.occurrence {
    background-color: var(--occurrence);
  }
  &.default {
    background-color: var(--default);
  }
  &.unknown {
    background-color: var(--unknown);
  }
`;

function computeNextIndexFromAction(
  current_index: number,
  action: RovingTabIndexUserActions,
  items: number
): number {
  switch (action) {
    case 'next':
      if (current_index === items) {
        return 0;
      }
      return current_index + 1;
    case 'previous':
      if (current_index === 0) {
        return items;
      }
      return current_index - 1;
    case 'last':
      return items;
    case 'first':
      return 0;
    default:
      throw new TypeError(`Invalid or not implemented reducer action - ${action}`);
  }
}

function snapshotVisibleTraceItems(nodes: BaseNode[], _version: number): BaseNode[] {
  return nodes.slice();
}

interface TraceProps {
  forceRerender: number;
  isLoading: boolean;
  manager: VirtualizedViewManager;
  onRowClick: (
    node: BaseNode,
    event: React.MouseEvent<HTMLElement>,
    index: number
  ) => void;
  previouslyFocusedNodeRef: React.MutableRefObject<BaseNode | null>;
  rerender: () => void;
  scheduler: TraceScheduler;
  trace: TraceTree;
  trace_id: string | undefined;
  onScrollToNode?: (node: BaseNode) => Promise<BaseNode | null>;
}

export function Trace({
  trace,
  onRowClick,
  onScrollToNode,
  manager,
  previouslyFocusedNodeRef,
  rerender,
  scheduler,
  forceRerender,
  trace_id,
  isLoading,
}: TraceProps) {
  const theme = useTheme();
  const pin = usePinnedAttribute();
  const {projects} = useProjects();
  const organization = useOrganization();
  const traceState = useTraceState();
  const traceDispatch = useTraceStateDispatch();
  const colorMode = useStore(ConfigStore, state => state.theme);

  const rerenderRef = useRef(rerender);
  // oxlint-disable-next-line react/refs
  rerenderRef.current = rerender;

  const treeRef = useRef(trace);
  // oxlint-disable-next-line react/refs
  treeRef.current = trace;

  const traceStateRef = useRef(traceState);
  // oxlint-disable-next-line react/refs
  traceStateRef.current = traceState;

  const traceStart = trace.root.space[0];
  const traceDuration = trace.root.space[1];

  const visibleTraceItems = useMemo(
    () => snapshotVisibleTraceItems(trace.list, forceRerender),
    [trace.list, forceRerender]
  );

  const timeCompressionOptions = useMemo((): TraceTimeCompressionManagerOptions => {
    const traceSpace: [start: number, duration: number] = [traceStart, traceDuration];
    return {
      enabled: traceState.preferences.compressed_timeline && trace.type === 'trace',
      traceSpace,
      nodes: visibleTraceItems,
      indicators: trace.indicators,
    };
  }, [
    trace.indicators,
    traceDuration,
    traceStart,
    trace.type,
    traceState.preferences.compressed_timeline,
    visibleTraceItems,
  ]);

  const timeCompressionOptionsRef = useRef(timeCompressionOptions);
  // oxlint-disable-next-line react/refs
  timeCompressionOptionsRef.current = timeCompressionOptions;

  useLayoutEffect(() => {
    // oxlint-disable-next-line react/immutability
    manager.timeCompressionOptions = timeCompressionOptions;
    manager.recomputeTimeCompression(timeCompressionOptions);
    manager.recomputeTimelineIntervals();
    manager.recomputeSpanToPXMatrix();
    manager.draw();
  }, [manager, timeCompressionOptions]);

  useLayoutEffect(() => {
    const onTraceViewChange: TraceEvents['set trace view'] = () => {
      manager.recomputeTimelineIntervals();
      manager.recomputeSpanToPXMatrix();
      manager.syncResetZoomButton();
      manager.draw();
    };
    const onPhysicalSpaceChange: TraceEvents['set container physical space'] = () => {
      manager.recomputeTimeCompression(timeCompressionOptionsRef.current);
      manager.recomputeTimelineIntervals();
      manager.recomputeSpanToPXMatrix();
      manager.draw();
    };
    const onTraceSpaceChange: TraceEvents['initialize trace space'] = () => {
      manager.recomputeTimeCompression(timeCompressionOptionsRef.current);
      manager.recomputeTimelineIntervals();
      manager.recomputeSpanToPXMatrix();
      manager.draw();
    };
    const onDividerResize: TraceEvents['divider resize'] = view => {
      manager.recomputeTimelineIntervals();
      manager.recomputeSpanToPXMatrix();
      manager.draw(view);
    };

    scheduler.on('set trace view', onTraceViewChange);
    scheduler.on('set trace space', onTraceSpaceChange);
    scheduler.on('set container physical space', onPhysicalSpaceChange);
    scheduler.on('initialize trace space', onTraceSpaceChange);
    scheduler.on('divider resize', onDividerResize);

    return () => {
      scheduler.off('set trace view', onTraceViewChange);
      scheduler.off('set trace space', onTraceSpaceChange);
      scheduler.off('set container physical space', onPhysicalSpaceChange);
      scheduler.off('initialize trace space', onTraceSpaceChange);
      scheduler.off('divider resize', onDividerResize);
    };
  }, [manager, scheduler]);

  const onNodeExpand = useCallback(
    (event: React.MouseEvent | React.KeyboardEvent, node: BaseNode, value: boolean) => {
      event.stopPropagation();

      node.expand(value, treeRef.current);
      rerenderRef.current();
    },
    []
  );

  const onRowKeyDown = useCallback(
    (event: React.KeyboardEvent, index: number, node: BaseNode) => {
      if (!manager.list) {
        return;
      }
      const action = getRovingIndexActionFromDOMEvent(event);
      if (action) {
        event.preventDefault();
        const nextIndex = computeNextIndexFromAction(
          index,
          action,
          treeRef.current.list.length - 1
        );

        traceDispatch({
          type: 'set roving index',
          index: nextIndex,
          node: treeRef.current.list[nextIndex]!,
          action_source: 'keyboard',
        });
      }

      if (event.key === 'ArrowLeft') {
        if (node.canCollapse) {
          onNodeExpand(event, node, false);
        }
      } else if (event.key === 'ArrowRight') {
        onNodeExpand(event, node, true);
      }
    },
    [manager, onNodeExpand, traceDispatch]
  );

  const projectLookup = useMemo(() => {
    return projects.reduce<Record<Project['slug'], Project['platform']>>(
      (acc, project) => {
        acc[project.slug] = project.platform;
        return acc;
      },
      {}
    );
  }, [projects]);

  const renderLoadingRow = useCallback(
    (n: VirtualizedRow) => {
      return (
        <TraceLoadingRow
          key={n.key}
          index={n.index}
          style={n.style}
          node={n.item}
          theme={theme}
          manager={manager}
        />
      );
    },
    [manager, theme]
  );

  const renderVirtualizedRow = useCallback(
    (n: VirtualizedRow) => {
      return (
        <RenderTraceRow
          key={n.key}
          index={n.index}
          organization={organization}
          previouslyFocusedNodeRef={previouslyFocusedNodeRef}
          tabIndex={traceState.rovingTabIndex.node === n.item ? 0 : -1}
          isSearchResult={traceState.search.resultsLookup.has(n.item)}
          searchResultsIteratorIndex={traceState.search.resultIndex}
          style={n.style}
          projects={projectLookup}
          node={n.item}
          manager={manager}
          theme={theme}
          onExpand={onNodeExpand}
          onRowClick={onRowClick}
          onRowKeyDown={onRowKeyDown}
          // oxlint-disable-next-line react/memo-dependencies
          tree={trace}
          trace_id={trace_id}
        />
      );
    },
    // we add forceRerender as a "unnecessary" dependency to trigger the virtualized list rerender
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [
      onNodeExpand,
      manager,
      previouslyFocusedNodeRef,
      onRowKeyDown,
      onRowClick,
      organization,
      projectLookup,
      traceState.rovingTabIndex.node,
      traceState.search.resultIteratorIndex,
      traceState.search.resultsLookup,
      traceState.search.resultIndex,
      theme,
      trace.type,
      forceRerender,
    ]
  );

  const render = useMemo(() => {
    return trace.type !== 'trace' || isLoading
      ? (r: any) => renderLoadingRow(r)
      : (r: any) => renderVirtualizedRow(r);
  }, [isLoading, renderLoadingRow, renderVirtualizedRow, trace.type]);

  const traceNode = trace.root.children[0];
  const traceStartTimestamp = traceNode?.space?.[0];

  const [scrollContainer, setScrollContainer] = useState<HTMLElement | null>(null);
  const virtualizedList = useVirtualizedList({
    manager,
    items: trace.list,
    container: scrollContainer,
    render,
    scheduler,
  });

  return (
    <TraceViewport>
      <TraceStylingWrapper
        ref={manager.registerContainerRef}
        className={`
        ${pin?.attribute ? 'WithPinnedAttribute' : ''}
        ${trace.root.space[1] === 0 ? 'Empty' : ''}
        ${trace.indicators.length > 0 ? 'WithIndicators' : ''}
        ${trace.type !== 'trace' || isLoading ? 'Loading' : ''}
        ${ConfigStore.get('theme')}`}
      >
        <div
          className="TraceScrollbarContainer"
          ref={manager.registerHorizontalScrollBarContainerRef}
        >
          <div className="TraceScrollbarScroller" />
        </div>
        {pin?.attribute ? (
          <Fragment>
            <TracePinnedAttributeHeader />
            <TraceAttributeDivider edge="left" manager={manager} />
            <TraceAttributeDivider edge="right" manager={manager} />
          </Fragment>
        ) : (
          <div className="TraceDivider" ref={manager.registerDividerRef} />
        )}
        <div
          className="TraceIndicatorsContainer"
          ref={manager.registerIndicatorContainerRef}
        >
          <div className="TraceIndicatorContainerMiddleLine" />
          {trace.indicators.length > 0
            ? trace.indicators.map((indicator, i) => {
                const status =
                  indicator.score === undefined
                    ? 'None'
                    : STATUS_TEXT[scoreToStatus(indicator.score)];
                const vital = indicator.type as WebVitals;

                const defaultFormatter = (value: number) =>
                  getFormattedDuration(value / 1000);
                const formatter =
                  WEB_VITALS_METERS_CONFIG[vital]?.formatter ?? defaultFormatter;

                return (
                  <Fragment key={i}>
                    <div
                      key={i}
                      ref={r => manager.registerIndicatorLabelRef(r, i, indicator)}
                      className={`TraceIndicatorLabelContainer ${status} ${colorMode}`}
                      onClick={
                        onScrollToNode
                          ? event => {
                              trackAnalytics('trace.trace_layout.zoom_to_fill', {
                                organization,
                              });
                              event.stopPropagation();
                              void onScrollToNode(indicator.node);
                              manager.onZoomToVital(indicator.start, indicator.type);
                            }
                          : undefined
                      }
                    >
                      <Tooltip
                        title={
                          <div>
                            {VITAL_DETAILS[`measurements.${vital}`]?.name}
                            <br />
                            {formatter(indicator.measurement.value)}
                            {status !== 'None' && ` - ${status}`}
                          </div>
                        }
                      >
                        <div className="TraceIndicatorLabel">{indicator.label}</div>
                      </Tooltip>
                    </div>
                    <div
                      ref={r => manager.registerIndicatorRef(r, i, indicator)}
                      className={`TraceIndicator ${indicator.poor ? 'Errored' : ''}`}
                    >
                      <div className={`TraceIndicatorLine ${status}`} />
                    </div>
                  </Fragment>
                );
              })
            : null}

          {manager.interval_bars.map((_, i) => {
            const indicatorTimestamp = manager.intervals[i] ?? 0;

            if (trace.type !== 'trace' || isLoading) {
              return null;
            }

            return (
              <div
                key={i}
                ref={r => manager.registerTimelineIndicatorRef(r, i)}
                className="TraceIndicator Timeline"
              >
                <div className="TraceIndicatorLabelContainer">
                  {indicatorTimestamp > 0
                    ? formatTraceDuration(manager.view.trace_view.x + indicatorTimestamp)
                    : '0s'}
                </div>
                <div className="TraceIndicatorLine" />
              </div>
            );
          })}
          {trace.type === 'trace' && !isLoading && (
            <CollapsedGapMarkers manager={manager} scrollContainer={scrollContainer} />
          )}
          {traceNode && traceStartTimestamp ? (
            <VerticalTimestampIndicators
              viewmanager={manager}
              traceStartTimestamp={traceStartTimestamp}
            />
          ) : null}
        </div>
        <div
          ref={setScrollContainer}
          data-test-id="trace-virtualized-list-scroll-container"
          id="trace-waterfall"
        >
          <div data-test-id="trace-virtualized-list">{virtualizedList.rendered}</div>
          <div className="TraceRow Hidden">
            <div
              className="TraceLeftColumn"
              ref={r => manager.registerGhostRowRef('list', r)}
            />
            {pin?.attribute && <div className="TracePinnedAttributeCell" />}
            <div
              className="TraceRightColumn"
              ref={r => manager.registerGhostRowRef('span_list', r)}
            />
          </div>
        </div>
      </TraceStylingWrapper>
    </TraceViewport>
  );
}

function RenderTraceRow(props: {
  index: number;
  isSearchResult: boolean;
  manager: VirtualizedViewManager;
  node: BaseNode;
  onExpand: (event: React.MouseEvent, node: BaseNode, value: boolean) => void;
  onRowClick: (
    node: BaseNode,
    event: React.MouseEvent<HTMLElement>,
    index: number
  ) => void;
  onRowKeyDown: (event: React.KeyboardEvent, index: number, node: BaseNode) => void;
  organization: Organization;
  previouslyFocusedNodeRef: React.MutableRefObject<BaseNode | null>;
  projects: Record<Project['slug'], Project['platform']>;
  searchResultsIteratorIndex: number | null;
  style: React.CSSProperties;
  tabIndex: number;
  theme: Theme;
  trace_id: string | undefined;
  tree: TraceTree;
}) {
  const node = props.node;
  const virtualized_index = props.index - props.manager.start_virtualized_index;
  const rowSearchClassName = `${props.isSearchResult ? 'SearchResult' : ''} ${props.searchResultsIteratorIndex === props.index ? 'Highlight' : ''} ${node.extra?.linkedTraceId && !isLinkedTraceNode(node) ? 'LinkedTraceSpan' : ''}`;

  const registerListColumnRef = useCallback(
    (ref: HTMLDivElement | null) => {
      props.manager.registerColumnRef('list', ref, virtualized_index, node);
    },
    [props.manager, node, virtualized_index]
  );

  const registerSpanColumnRef = useCallback(
    (ref: HTMLDivElement | null) => {
      props.manager.registerColumnRef('span_list', ref, virtualized_index, node);
    },
    [props.manager, node, virtualized_index]
  );

  const registerSpanArrowRef = useCallback(
    (ref: any) => {
      props.manager.registerArrowRef(ref, node.space, virtualized_index);
    },
    [props.manager, node, virtualized_index]
  );

  const onRowClickProp = props.onRowClick;
  const onRowClick = useCallback(
    (event: React.MouseEvent<HTMLElement>) => {
      onRowClickProp(node, event, props.index);
    },
    [props.index, node, onRowClickProp]
  );

  const onRowKeyDownProp = props.onRowKeyDown;
  const onRowKeyDown = useCallback(
    (event: React.KeyboardEvent) => onRowKeyDownProp(event, props.index, node),
    [props.index, node, onRowKeyDownProp]
  );

  const onRowDoubleClick = useCallback(
    (e: React.MouseEvent) => {
      trackAnalytics('trace.trace_layout.zoom_to_fill', {
        organization: props.organization,
      });
      e.stopPropagation();
      props.manager.onZoomIntoSpace(node.space);
    },
    [node, props.manager, props.organization]
  );

  const onSpanRowArrowClick = useCallback(
    (_e: React.MouseEvent) => {
      props.manager.onBringRowIntoView(node.space);
    },
    [node.space, props.manager]
  );

  const onExpandProp = props.onExpand;
  const onExpand = useCallback(
    (e: React.MouseEvent) => {
      onExpandProp(e, node, !node.expanded);
    },
    [node, onExpandProp]
  );
  const onExpandDoubleClick = useCallback((e: React.MouseEvent) => {
    e.stopPropagation();
  }, []);

  const spanColumnClassName =
    props.index % 2 === 1
      ? TRACE_RIGHT_COLUMN_ODD_CLASSNAME
      : TRACE_RIGHT_COLUMN_EVEN_CLASSNAME;

  const listColumnClassName = node.isRootNodeChild()
    ? TRACE_CHILDREN_COUNT_WRAPPER_ORPHANED_CLASSNAME
    : TRACE_CHILDREN_COUNT_WRAPPER_CLASSNAME;

  const listColumnStyle: React.CSSProperties = {
    paddingLeft: TraceTree.depth(node) * props.manager.row_depth_padding,
  };

  const rowProps: TraceRowProps<BaseNode> = {
    pinnedAttributeCell: <TracePinnedAttributeCell node={node} />,
    onExpand,
    onRowClick,
    onRowKeyDown,
    previouslyFocusedNodeRef: props.previouslyFocusedNodeRef,
    onSpanArrowClick: onSpanRowArrowClick,
    manager: props.manager,
    index: props.index,
    theme: props.theme,
    style: props.style,
    projects: props.projects,
    tabIndex: props.tabIndex,
    onRowDoubleClick,
    trace_id: props.trace_id,
    node: props.node,
    virtualized_index,
    listColumnStyle,
    listColumnClassName,
    spanColumnClassName,
    onExpandDoubleClick,
    rowSearchClassName,
    registerListColumnRef,
    registerSpanColumnRef,
    registerSpanArrowRef,
  };

  return node.renderWaterfallRow(rowProps);
}

function VerticalTimestampIndicators({
  viewmanager,
  traceStartTimestamp,
}: {
  traceStartTimestamp: number;
  viewmanager: VirtualizedViewManager;
}) {
  useEffect(() => {
    function replayTimestampListener({
      currentTime,
      currentHoverTime,
    }: {
      currentHoverTime: number | undefined;
      currentTime: number;
    }) {
      if (viewmanager.vertical_indicators['replay_timestamp.current']) {
        viewmanager.vertical_indicators['replay_timestamp.current'].timestamp =
          traceStartTimestamp + currentTime;
      }

      if (viewmanager.vertical_indicators['replay_timestamp.hover']) {
        viewmanager.vertical_indicators['replay_timestamp.hover'].timestamp =
          currentHoverTime ? traceStartTimestamp + currentHoverTime : undefined;
      }

      // When timestamp is changing, it needs to be redrawn
      // if it is out of bounds, we need to scroll to it
      viewmanager.drawVerticalIndicators();
      viewmanager.maybeSyncViewWithVerticalIndicator('replay_timestamp.current');
    }

    replayPlayerTimestampEmitter.on('replay timestamp change', replayTimestampListener);

    return () => {
      replayPlayerTimestampEmitter.off(
        'replay timestamp change',
        replayTimestampListener
      );
    };
  }, [traceStartTimestamp, viewmanager]);

  const registerReplayCurrentTimestampRef = useCallback(
    (ref: HTMLDivElement | null) => {
      viewmanager.registerVerticalIndicator('replay_timestamp.current', {
        ref,
        timestamp: undefined,
      });
    },
    [viewmanager]
  );

  const registerReplayHoverTimestampRef = useCallback(
    (ref: HTMLDivElement | null) => {
      viewmanager.registerVerticalIndicator('replay_timestamp.hover', {
        ref,
        timestamp: undefined,
      });
    },
    [viewmanager]
  );

  return (
    <Fragment>
      <div ref={registerReplayCurrentTimestampRef} className="TraceIndicator Timeline">
        <div className="Indicator CurrentReplayTimestamp" />
      </div>
      <div ref={registerReplayHoverTimestampRef} className="TraceIndicator Timeline">
        <div className="Indicator HoverReplayTimestamp" />
      </div>
    </Fragment>
  );
}

/**
 * This is a wrapper around the Trace component to apply styles
 * to the trace tree. It exists because we _do not_ want to trigger
 * emotion's css parsing logic as it is very slow and will cause
 * the scrolling to flicker.
 */
const TraceViewport = styled('div')`
  position: absolute;
  grid-area: trace;
  width: 100%;
  height: 100%;
  overflow-x: auto;
  overflow-y: hidden;
`;

const TraceStylingWrapper = styled('div')`
  margin: auto;
  overscroll-behavior: none;
  /* oxlint-disable-next-line @sentry/scraps/use-semantic-token */
  box-shadow: 0 0 0 1px ${p => p.theme.tokens.border.neutral.muted};
  position: absolute;
  left: 0;
  top: 0;
  width: 100%;
  height: 100%;
  grid-area: trace;
  padding-top: 38px;

  &.WithPinnedAttribute {
    min-width: calc(320px + var(--trace-scrollbar-width, 0px));

    .TracePinnedAttributeCell {
      width: var(--pinned-attribute-width);
      flex-shrink: 0;
    }

    .TraceLeftColumn,
    .TraceRow.Collapsed .TraceLeftColumn {
      width: var(--pinned-list-width);
      flex-shrink: 0;
    }

    .TraceRightColumn {
      flex-shrink: 0;
    }

    .TracePinnedAttributeHeader {
      position: absolute;
      top: 0;
      left: var(--pinned-list-width);
      width: var(--pinned-attribute-width);
      height: 38px;
      z-index: 11;
      background: ${p => p.theme.tokens.background.primary};
    }

    .TraceAttributeDivider {
      width: 6px;
      transform: translateX(-3px);
      touch-action: none;
      user-select: none;
      z-index: 12;

      &.left {
        left: var(--pinned-list-width);
      }
      &.right {
        left: calc(var(--pinned-list-width) + var(--pinned-attribute-width));
      }
      &:focus-visible {
        outline: 2px solid ${p => p.theme.tokens.focus.default};
      }
    }
  }

  &.WithIndicators {
    &:before {
      background-color: ${p => p.theme.tokens.background.primary};
      height: 38px;

      .TraceScrollbarContainer {
        height: 44px;
      }
    }

    .TraceIndicator.Timeline {
      .TraceIndicatorLabelContainer {
        top: 22px;
      }
      .TraceIndicatorLine {
        top: 30px;
      }

      .Indicator {
        top: 44px;
      }
    }
  }

  &:before {
    content: '';
    position: absolute;
    left: 0;
    top: 0;
    width: 100%;
    height: 38px;
    background-color: ${p => p.theme.tokens.background.primary};
    border-bottom: 1px solid ${p => p.theme.tokens.border.primary};
    z-index: 10;
  }

  &.Loading {
    .TraceRow {
      .TraceLeftColumnInner {
        width: 100%;
      }
    }

    .TraceRightColumn {
      background-color: transparent !important;
    }

    .TraceDivider {
      pointer-events: none;
    }
  }

  &.Empty {
    .TraceIcon {
      left: 50%;
    }
  }

  .TraceScrollbarContainer {
    left: 0;
    top: 0;
    height: 38px;
    position: absolute;
    overflow-x: auto;
    overscroll-behavior: none;
    will-change: transform;
    z-index: 10;
    display: flex;
    align-items: center;

    .TraceScrollbarScroller {
      height: 1px;
      pointer-events: none;
      visibility: hidden;
    }

    .TraceScrollbarHandle {
      width: 24px;
      height: 12px;
      border-radius: ${p => p.theme.radius.md};
    }
  }

  .TraceDivider {
    position: absolute;
    height: 100%;
    background-color: transparent;
    top: 0;
    cursor: ew-resize;
    z-index: 10;

    &:before {
      content: '';
      position: absolute;
      width: 1px;
      height: 100%;
      /* oxlint-disable-next-line @sentry/scraps/use-semantic-token */
      background-color: ${p => p.theme.tokens.border.primary};
      left: 50%;
    }

    &:hover {
      &:before {
        background-color: ${p => p.theme.tokens.background.accent.vibrant};
      }
    }
  }

  .TraceIndicatorsContainer {
    overflow: hidden;
    width: 100%;
    height: 100%;
    position: absolute;
    right: 0;
    top: 0;
    z-index: 10;
    pointer-events: none;
  }

  .TraceIndicatorContainerMiddleLine {
    position: absolute;
    top: 18px;
    /* oxlint-disable-next-line @sentry/scraps/use-semantic-token */
    background-color: ${p => p.theme.tokens.border.primary};
    width: 100%;
    height: 1px;
  }

  .TraceCollapsedGapMarker {
    opacity: 0;
    position: absolute;
    top: 0;
    height: 100%;
    pointer-events: none;
    z-index: 2;
  }

  .TraceCollapsedGapMarkerBreak {
    position: absolute;
    top: 19px;
    left: -2px;
    right: -2px;
    height: calc(100% - 19px);
    box-sizing: border-box;
    color: ${p => p.theme.tokens.content.secondary};
    background-color: color-mix(in srgb, currentColor 8%, transparent);
    background-image: repeating-linear-gradient(
      135deg,
      transparent 0 8px,
      color-mix(in srgb, currentColor 24%, transparent) 8px 10px
    );
    border-left: 1px solid color-mix(in srgb, currentColor 52%, transparent);
    border-right: 1px solid color-mix(in srgb, currentColor 52%, transparent);
  }

  .TraceCollapsedGapMarkerPill {
    position: relative;
    top: 20px;
    font-size: 10px;
    font-weight: ${p => p.theme.font.weight.sans.regular};
    color: ${p => p.theme.tokens.content.secondary};
    background-color: ${p => p.theme.tokens.background.primary};
    line-height: ${p => p.theme.font.lineHeight.compressed};
    white-space: nowrap;
    padding: ${p => p.theme.space['2xs']} ${p => p.theme.space.sm};
    border-radius: 100px;
    border: 1px solid ${p => p.theme.tokens.border.primary};
    cursor: default;
  }

  .TraceIndicatorLabelContainer {
    min-width: 34px;
    text-align: center;
    position: absolute;
    font-size: 10px;
    font-weight: ${p => p.theme.font.weight.sans.medium};
    background-color: ${p => p.theme.tokens.background.primary};
    color: ${p => p.theme.tokens.content.primary};
    border-radius: 100px;
    border: 1px solid ${p => p.theme.tokens.border.primary};
    display: inline-block;
    line-height: ${p => p.theme.font.lineHeight.compressed};
    margin-top: ${p => p.theme.space['2xs']};
    white-space: nowrap;
    pointer-events: auto;
    cursor: pointer;

    &:hover {
      z-index: 10;
      & + div {
        z-index: 10;
      }
    }

    &.Poor {
      color: ${p => p.theme.colors.red400};
      border: 1px solid ${p => p.theme.colors.red400};

      &.light {
        background-color: rgb(251 232 233);
      }

      &.dark {
        background-color: rgb(63 17 20);
      }
    }

    &.None {
      color: ${p => p.theme.tokens.content.secondary};
      border: 1px solid ${p => p.theme.tokens.border.primary};

      &.light {
        background-color: rgb(245 245 245);
      }

      &.dark {
        background-color: rgb(60 59 59);
      }
    }

    &.Meh {
      color: ${p => p.theme.colors.yellow500};
      border: 1px solid ${p => p.theme.colors.yellow400};

      &.light {
        background-color: rgb(249 244 224);
      }

      &.dark {
        background-color: rgb(45 41 17);
      }
    }

    &.Good {
      color: ${p => p.theme.colors.green400};
      border: 1px solid ${p => p.theme.colors.green400};

      &.light {
        background-color: rgb(232 241 239);
      }

      &.dark {
        background-color: rgb(9 37 30);
      }
    }
  }

  .TraceIndicatorLabel {
    padding: ${p => p.theme.space['2xs']};
    border-radius: 100px;
    user-select: none;
  }

  .TraceIndicator {
    width: 3px;
    height: 100%;
    top: 0;
    position: absolute;

    .TraceIndicatorLine {
      width: 1px;
      height: 100%;
      top: 20px;
      position: absolute;
      left: 50%;
      transform: translate(-2px, -7px);
      background: repeating-linear-gradient(
          to bottom,
          transparent 0 4px,
          ${p => p.theme.tokens.dataviz.semantic.neutral} 4px 8px
        )
        80%/2px 100% no-repeat;

      &.Poor {
        background: repeating-linear-gradient(
            to bottom,
            transparent 0 4px,
            ${p => p.theme.tokens.dataviz.semantic.neutral} 4px 8px
          )
          80%/2px 100% no-repeat;
      }

      &.None {
        background: repeating-linear-gradient(
            to bottom,
            transparent 0 4px,
            ${p => p.theme.tokens.dataviz.semantic.neutral} 4px 8px
          )
          80%/2px 100% no-repeat;
      }

      &.Meh {
        background: repeating-linear-gradient(
            to bottom,
            transparent 0 4px,
            ${p => p.theme.tokens.dataviz.semantic.meh} 4px 8px
          )
          80%/2px 100% no-repeat;
      }

      &.Good {
        background: repeating-linear-gradient(
            to bottom,
            transparent 0 4px,
            ${p => p.theme.tokens.dataviz.semantic.good} 4px 8px
          )
          80%/2px 100% no-repeat;
      }
    }

    .Indicator {
      width: 1px;
      height: 100%;
      position: absolute;
      left: 50%;
      transform: translateX(-2px);
      top: 26px;

      &.CurrentReplayTimestamp {
        background: ${p => p.theme.tokens.graphics.accent.vibrant};
      }

      &.HoverReplayTimestamp {
        background: ${p => p.theme.tokens.background.transparent.accent.muted};
      }
    }

    &.Errored {
      .TraceIndicatorLabelContainer {
        border: 1px solid ${p => p.theme.tokens.border.danger.vibrant};
        color: ${p => p.theme.tokens.content.danger};
      }

      .TraceIndicatorLine {
        background: repeating-linear-gradient(
            to bottom,
            transparent 0 4px,
            ${p => p.theme.tokens.dataviz.semantic.bad} 4px 8px
          )
          80%/2px 100% no-repeat;
      }
    }

    &.Timeline {
      opacity: 1;
      z-index: 1;
      pointer-events: none;

      .TraceIndicatorLabelContainer {
        font-weight: ${p => p.theme.font.weight.sans.regular};
        min-width: 0;
        top: 22px;
        width: auto;
        border: none;
        background-color: transparent;
        color: ${p => p.theme.tokens.content.secondary};
      }

      .TraceIndicatorLine {
        background: ${p => p.theme.colors.gray100};
        top: 8px;
      }
    }
  }

  &.light {
    .TracePattern {
      &.info {
        --pattern-odd: ${p => p.theme.tokens.content.accent};
        --pattern-even: ${p => p.theme.tokens.graphics.accent.vibrant};
      }
      &.warning {
        --pattern-odd: ${p => p.theme.colors.yellow500};
        --pattern-even: ${p => p.theme.colors.yellow400};
      }
      &.occurrence {
        --pattern-odd: ${p => p.theme.tokens.content.accent};
        --pattern-even: ${p => p.theme.tokens.graphics.accent.vibrant};
      }

      &.profile {
        --pattern-odd: rgba(58, 17, 95, 0.55);
        --pattern-even: transparent;
      }

      /* hardcoded until new color scales are added to theme */
      &.missing_instrumentation {
        --pattern-odd: ${p => p.theme.tokens.background.tertiary};
        --pattern-even: ${p => p.theme.tokens.background.primary};
      }

      &.error,
      &.fatal {
        --pattern-odd: ${p => p.theme.colors.red500};
        --pattern-even: ${p => p.theme.colors.red400};
      }

      /* false positive for grid layout */
      /* stylelint-disable */
      &.default {
      }
      &.unknown {
      }
      /* stylelint-enable */
    }
  }

  &.dark {
    .TracePattern {
      &.info {
        --pattern-odd: ${p => p.theme.tokens.content.accent};
        --pattern-even: ${p => p.theme.tokens.graphics.accent.vibrant};
      }
      &.warning {
        --pattern-odd: ${p => p.theme.colors.yellow500};
        --pattern-even: ${p => p.theme.colors.yellow400};
      }
      &.occurrence {
        --pattern-odd: ${p => p.theme.tokens.content.accent};
        --pattern-even: ${p => p.theme.tokens.graphics.accent.vibrant};
      }

      &.profile {
        --pattern-odd: rgba(58, 17, 95, 0.55);
        --pattern-even: transparent;
      }

      /* hardcoded until new color scales are added to theme */
      &.missing_instrumentation {
        --pattern-odd: ${p => p.theme.colors.surface200};
        --pattern-even: ${p => p.theme.colors.surface400};
      }

      &.error,
      &.fatal {
        --pattern-odd: ${p => p.theme.colors.red500};
        --pattern-even: ${p => p.theme.colors.red400};
      }
      /* stylelint-disable */
      &.default {
      }
      &.unknown {
      }
      /* stylelint-enable */
    }
  }

  .TraceRow {
    display: flex;
    align-items: center;
    position: absolute;
    height: 24px;
    width: 100%;
    transition: none;
    font-size: ${p => p.theme.font.size.sm};
    transform: translateZ(0);

    --row-background-odd: ${p => p.theme.tokens.background.secondary};
    --row-background-hover: ${p =>
      p.theme.tokens.interactive.transparent.neutral.background.hover};
    --row-background-focused: ${p => p.theme.tokens.background.tertiary};
    --row-outline: ${p => p.theme.tokens.focus.default};
    --row-children-button-border-color: ${p => p.theme.tokens.border.neutral.muted};

    /* allow empty blocks so we can keep an exhaustive list of classnames for future reference */
    /* stylelint-disable */
    &.info {
    }
    &.warning {
      color: ${p => p.theme.tokens.content.warning};
      --row-children-button-border-color: ${p => p.theme.tokens.content.warning};
      --row-outline: ${p => p.theme.tokens.content.warning};
    }
    &.debug {
    }
    &.error,
    &.fatal,
    &.occurrence {
      color: ${p => p.theme.tokens.content.danger};
      --row-children-button-border-color: ${p => p.theme.tokens.content.danger};
      --row-outline: ${p => p.theme.tokens.content.danger};
    }
    &.default {
    }
    &.unknown {
    }

    &.Hidden {
      position: absolute;
      height: 100%;
      width: 100%;
      top: 0;
      z-index: -1;
      &:hover {
        background-color: transparent;
      }
      * {
        cursor: default !important;
      }
    }

    .TraceIcon {
      position: absolute;
      top: 50%;
      transform: translate(-50%, -50%) scaleX(var(--inverse-span-scale)) translateZ(0);
      background-color: ${p => p.theme.tokens.background.primary};
      width: 18px !important;
      height: 18px !important;
      border-radius: 50%;
      display: flex;
      align-items: center;
      justify-content: center;
      z-index: 1;

      ${traceIssueIconBackgroundStyles}

      &.profile {
        background-color: var(--profile);
      }

      svg {
        width: 12px;
        height: 12px;
        fill: ${p => p.theme.colors.white};
      }

      &.profile svg {
        margin-left: ${p => p.theme.space['2xs']};
      }

      &.info,
      &.warning,
      &.occurrence,
      &.default,
      &.unknown {
        svg {
          transform: translateY(-1px);
        }
      }
    }

    .TraceIconGroup {
      position: absolute;
      top: 50%;
      transform: translate(-50%, -50%) scaleX(var(--inverse-span-scale)) translateZ(0);
      display: flex;
      align-items: center;
      gap: ${p => p.theme.space['2xs']};
      height: 18px;
      min-width: 18px;
      padding: 0 5px 0 5px;
      box-sizing: border-box;
      border-radius: ${p => p.theme.radius.lg};
      color: ${p => p.theme.colors.white};
      z-index: 1;

      ${traceIssueIconBackgroundStyles}

      .TraceIconGlyph {
        flex: 0 0 auto;
        width: 12px;
        height: 12px;
        display: flex;
        align-items: center;
        justify-content: center;
      }

      svg {
        width: 12px;
        height: 12px;
        fill: currentColor;
      }
    }

    .TraceIconGroupStart {
      transform-origin: left center;
      transform: translate(0, -50%) scaleX(var(--inverse-span-scale))
        translateX(${p => p.theme.space['2xs']}) translateZ(0);
    }

    .TraceIconGroupEnd {
      transform-origin: right center;
      transform: translate(-100%, -50%) scaleX(var(--inverse-span-scale))
        translateX(calc(-1 * ${p => p.theme.space['2xs']})) translateZ(0);
    }

    .TraceIconStart {
      transform-origin: left center;
      transform: translate(0, -50%) scaleX(var(--inverse-span-scale))
        translateX(${p => p.theme.space['2xs']}) translateZ(0);
    }

    .TraceIconEnd {
      transform-origin: right center;
      transform: translate(-100%, -50%) scaleX(var(--inverse-span-scale))
        translateX(calc(-1 * ${p => p.theme.space['2xs']})) translateZ(0);
    }

    .TraceIconCount {
      min-width: 8px;
      font-size: ${p => p.theme.font.size.xs};
      line-height: 18px;
      text-align: center;
      font-variant-numeric: tabular-nums;
    }

    .TracePatternContainer {
      position: absolute;
      width: 100%;
      height: 100%;
      overflow: hidden;
    }

    .TracePattern {
      left: 0;
      width: 1000000px;
      height: 100%;
      position: absolute;
      transform-origin: left center;
      transform: scaleX(var(--inverse-span-scale)) translateZ(0);
      background-image: linear-gradient(
        135deg,
        var(--pattern-even) 1%,
        var(--pattern-even) 11%,
        var(--pattern-odd) 11%,
        var(--pattern-odd) 21%,
        var(--pattern-even) 21%,
        var(--pattern-even) 31%,
        var(--pattern-odd) 31%,
        var(--pattern-odd) 41%,
        var(--pattern-even) 41%,
        var(--pattern-even) 51%,
        var(--pattern-odd) 51%,
        var(--pattern-odd) 61%,
        var(--pattern-even) 61%,
        var(--pattern-even) 71%,
        var(--pattern-odd) 71%,
        var(--pattern-odd) 81%,
        var(--pattern-even) 81%,
        var(--pattern-even) 91%,
        var(--pattern-odd) 91%,
        var(--pattern-odd) 101%
      );
      background-size: 25.5px 17px;
    }

    .TraceRightColumn.Odd {
      background-color: var(--row-background-odd);
    }

    &:hover {
      background-color: var(--row-background-hovered);
    }

    &.Highlight {
      box-shadow: inset 0 0 0 1px ${p => p.theme.tokens.focus.default} !important;

      .TraceLeftColumn {
        box-shadow: inset 0px 0 0px 1px ${p => p.theme.tokens.focus.default} !important;
      }
    }

    &.Highlight,
    &:focus,
    &[tabindex='0'] {
      outline: none;
      background-color: var(--row-background-focused);

      .TraceRightColumn.Odd {
        background-color: transparent !important;
      }
    }

    &:focus,
    &[tabindex='0'] {
      background-color: var(--row-background-focused);
      box-shadow: inset 0 0 0 1px var(--row-outline) !important;

      .TraceLeftColumn {
        box-shadow: inset 0px 0 0px 1px var(--row-outline) !important;
      }
      .TraceRightColumn.Odd {
        background-color: transparent !important;
      }
    }

    &.SearchResult {
      background-color: ${p => p.theme.colors.yellow100};

      .TraceRightColumn {
        background-color: transparent;
      }
    }

    &.Autogrouped {
      color: ${p => p.theme.tokens.content.accent};

      .TraceDescription {
        font-weight: ${p => p.theme.font.weight.sans.medium};
      }

      .TraceChildrenCountWrapper {
        button {
          color: ${p => p.theme.tokens.content.onVibrant.light};
          background-color: ${p => p.theme.tokens.background.accent.vibrant};
        }
        svg {
          fill: ${p => p.theme.tokens.content.onVibrant.light};
        }
      }

      &.error {
        color: ${p => p.theme.tokens.content.danger};

        .TraceChildrenCountWrapper {
          button {
            color: ${p => p.theme.tokens.content.onVibrant.light};
            background-color: ${p => p.theme.tokens.background.danger.vibrant};
          }
        }
      }
    }

    &.Collapsed {
      background-color: ${p => p.theme.tokens.background.secondary};
      border-bottom: 1px solid ${p => p.theme.tokens.border.neutral.muted};
      border-top: 1px solid ${p => p.theme.tokens.border.neutral.muted};

      .TraceLeftColumn {
        padding-left: 14px;
        width: 100%;
        color: ${p => p.theme.tokens.content.secondary};

        .TraceLeftColumnInner {
          padding-left: 0 !important;
        }
      }
    }
  }

  .TraceLeftColumn {
    height: 100%;
    white-space: nowrap;
    display: flex;
    align-items: center;
    overflow: hidden;
    will-change: width;
    box-shadow: inset 1px 0 0px 0px transparent;
    cursor: pointer;

    width: calc(var(--list-column-width) * 100%);

    .TraceLeftColumnInner {
      height: 100%;
      white-space: nowrap;
      display: flex;
      align-items: center;
      will-change: transform;
      transform-origin: left center;
      padding-right: ${p => p.theme.space.xl};

      img {
        width: 16px;
        height: 16px;
      }
    }
  }

  .TraceRightColumn {
    height: 100%;
    overflow: hidden;
    position: relative;
    display: flex;
    align-items: center;
    will-change: width;
    z-index: 1;
    cursor: pointer;

    width: calc(var(--span-column-width) * 100%);

    &:hover {
      .TraceArrow.Visible {
        opacity: 1;
        transition: 300ms 300ms ease-out;
        pointer-events: auto;
      }
    }
  }

  .TraceBar {
    position: absolute;
    height: 16px;
    width: 100%;
    background-color: black;
    transform-origin: left center;

    &.Invisible {
      background-color: transparent !important;

      > div {
        height: 100%;
      }
    }

    svg {
      width: 14px;
      height: 14px;
    }
  }

  /* A linked trace (e.g. the server trace of a pageload's document request) shown in place */
  .TraceRow.LinkedTraceBoundary,
  .TraceRow.LinkedTraceSpan {
    > div {
      background-image: linear-gradient(
        ${p => p.theme.tokens.background.transparent.accent.muted},
        ${p => p.theme.tokens.background.transparent.accent.muted}
      );
    }

    > .TraceLeftColumn {
      box-shadow: inset 3px 0 0 ${p => p.theme.tokens.border.accent.vibrant};
    }
  }

  .TraceRow.LinkedTraceBoundary {
    > div {
      background-image:
        linear-gradient(
          ${p => p.theme.tokens.background.transparent.accent.muted},
          ${p => p.theme.tokens.background.transparent.accent.muted}
        ),
        linear-gradient(
          ${p => p.theme.tokens.background.transparent.accent.muted},
          ${p => p.theme.tokens.background.transparent.accent.muted}
        );
    }

    .LinkedTraceBadge {
      display: inline-flex;
      align-items: center;
      gap: ${p => p.theme.space.xs};
      height: 18px;
      padding: 0 ${p => p.theme.space.sm};
      margin-right: ${p => p.theme.space.sm};
      border-radius: ${p => p.theme.radius.sm};
      background: ${p => p.theme.tokens.background.primary};
      border: 1px solid ${p => p.theme.tokens.border.accent.moderate};
      color: ${p => p.theme.tokens.content.accent};
      font-weight: ${p => p.theme.font.weight.sans.medium};
      font-size: ${p => p.theme.font.size.xs};
      white-space: nowrap;
      flex-shrink: 0;

      svg {
        fill: currentColor;
      }
    }

    .TraceDescription {
      font-weight: ${p => p.theme.font.weight.sans.medium};
    }

    .LinkedTraceMeta {
      margin-left: ${p => p.theme.space.sm};
      color: ${p => p.theme.tokens.content.secondary};
      font-size: ${p => p.theme.font.size.xs};
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
    }

    .LinkedTraceOpen {
      display: inline-flex;
      align-items: center;
      margin-left: ${p => p.theme.space.xs};
      padding: 2px;
      border: none;
      border-radius: ${p => p.theme.radius.xs};
      background: none;
      color: ${p => p.theme.tokens.content.secondary};
      cursor: pointer;
      flex-shrink: 0;

      svg {
        fill: currentColor;
      }

      &:hover {
        color: ${p => p.theme.tokens.content.accent};
        background: ${p => p.theme.tokens.background.transparent.accent.muted};
      }
    }

    .LinkedTraceBar {
      box-shadow:
        inset 0 2px 0 ${p => p.theme.tokens.border.accent.vibrant},
        inset 0 -2px 0 ${p => p.theme.tokens.border.accent.vibrant};
    }
  }

  .TraceArrow {
    position: absolute;
    pointer-events: none;
    top: 0;
    width: 14px;
    height: 24px;
    opacity: 0;
    background-color: transparent;
    border: none;
    transition: 60ms ease-out;
    font-size: ${p => p.theme.font.size.md};
    color: ${p => p.theme.tokens.content.secondary};
    padding: 0 ${p => p.theme.space['2xs']};
    display: flex;
    align-items: center;

    svg {
      fill: ${p => p.theme.tokens.content.secondary};
    }

    &.Left {
      left: 0;
    }
    &.Right {
      right: 0;
      transform: rotate(180deg);
    }
  }

  /* Centered on the middle of the row, like the span bar */
  .TraceBarDuration {
    position: absolute;
    top: 0;
    bottom: 0;
    display: flex;
    align-items: center;
    gap: ${CLOCK_DRIFT_ICON_GAP_PX}px;
    transform-origin: left center;
    font-size: ${p => p.theme.font.size.xs};
    line-height: ${p => p.theme.font.lineHeight.compressed};
    color: ${p => p.theme.tokens.content.secondary};
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }

  /*
   * Trims the text's box to the height of its digits, so centering the box centers the digits.
   * Without this, the box includes space for descenders that durations don't have, and the digits
   * sit above the center.
   */
  .TraceBarDurationText {
    text-box: trim-both cap alphabetic;
  }

  .TraceClockDriftIcon {
    display: flex;
  }

  .TraceClockDriftGhost {
    position: absolute;
    left: 0;
    height: 16px;
    border: 1px dashed ${p => p.theme.tokens.graphics.neutral.moderate};
    background-color: ${p => p.theme.tokens.graphics.neutral.muted};
  }

  .TraceClockDriftConnector {
    position: absolute;
    left: 0;
    top: 0;
    bottom: 0;
    color: ${p => p.theme.tokens.graphics.neutral.moderate};
    /* It can span the whole row, so a tooltip would show far from the cursor */
    pointer-events: none;

    /* The dashed line */
    &::before {
      content: '';
      position: absolute;
      left: 0;
      right: 0;
      top: calc(50% - 0.5px);
      height: 1px;
      background-image: repeating-linear-gradient(
        to right,
        currentColor 0 4px,
        transparent 4px 7px
      );
    }

    /* The arrowhead */
    &::after {
      content: '';
      position: absolute;
      top: calc(50% - 3.5px);
      border-top: 3.5px solid transparent;
      border-bottom: 3.5px solid transparent;
    }

    &[data-direction='right']::after {
      right: 0;
      border-left: 5px solid currentColor;
    }

    &[data-direction='left']::after {
      left: 0;
      border-right: 5px solid currentColor;
    }

    /* An end beyond the edge of the view fades out */
    &[data-fade='left'] {
      mask-image: linear-gradient(
        to right,
        transparent,
        black ${CLOCK_DRIFT_CONNECTOR_FADE_PX}px
      );
    }

    &[data-fade='right'] {
      mask-image: linear-gradient(
        to left,
        transparent,
        black ${CLOCK_DRIFT_CONNECTOR_FADE_PX}px
      );
    }

    &[data-fade='both'] {
      mask-image: linear-gradient(
        to right,
        transparent,
        black ${CLOCK_DRIFT_CONNECTOR_FADE_PX}px,
        black calc(100% - ${CLOCK_DRIFT_CONNECTOR_FADE_PX}px),
        transparent
      );
    }

    &[data-target-clipped='true']::after {
      display: none;
    }
  }

  .TraceClockDriftConnectorHint {
    position: absolute;
    left: 0;
    top: 0;
    bottom: 0;
  }

  .TraceChildrenCount {
    height: 16px;
    white-space: nowrap;
    min-width: 30px;
    display: flex;
    align-items: center;
    justify-content: center;
    border-radius: 99px;
    padding: 0px ${p => p.theme.space.xs};
    transition: all 0.15s ease-in-out;
    background: ${p => p.theme.tokens.background.primary};
    border: 1.5px solid var(--row-children-button-border-color);
    line-height: 0;
    z-index: 1;
    font-size: 10px;
    box-shadow: ${p => p.theme.shadow.low};
    margin-right: ${p => p.theme.space.md};

    .TraceChildrenCountContent {
      + .TraceChildrenCountAction {
        margin-left: ${p => p.theme.space['2xs']};
      }
    }

    .TraceChildrenCountAction {
      position: relative;
      display: flex;
      align-items: center;
      justify-content: center;
    }

    .TraceActionsLoadingIndicator {
      margin: 0;
      position: absolute;
      top: 50%;
      left: 50%;
      transform: translate(-50%, -50%);
      background-color: ${p => p.theme.tokens.background.primary};

      animation: show 0.1s ease-in-out forwards;

      @keyframes show {
        from {
          opacity: 0;
          transform: translate(-50%, -50%) scale(0.86);
        }
        to {
          opacity: 1;
          transform: translate(-50%, -50%) scale(1);
        }
      }

      .scraps-spinner-ring {
        border-width: ${p => p.theme.border.xl};
      }

      .scraps-spinner-message {
        display: none;
      }
    }

    svg {
      width: 7px;
      transition: none;
    }
  }

  .TraceChildrenCountWrapper {
    display: flex;
    justify-content: flex-end;
    align-items: center;
    min-width: 44px;
    height: 100%;
    position: relative;

    button {
      transition: none;
    }

    svg {
      fill: currentColor;
    }

    &.Orphaned {
      .TraceVerticalConnector,
      .TraceVerticalLastChildConnector,
      .TraceExpandedVerticalConnector {
        border-left: 2px dashed ${p => p.theme.tokens.border.neutral.muted};
      }

      &::before {
        border-bottom: 2px dashed ${p => p.theme.tokens.border.neutral.muted};
      }
    }

    &.Root {
      &:before,
      .TraceVerticalLastChildConnector {
        visibility: hidden;
      }
    }

    &::before {
      content: '';
      display: block;
      width: 50%;
      height: 2px;
      border-bottom: 2px solid ${p => p.theme.tokens.border.neutral.muted};
      position: absolute;
      left: 0;
      top: 50%;
      transform: translateY(-50%);
    }

    &::after {
      content: '';
      /* oxlint-disable-next-line @sentry/scraps/use-semantic-token */
      background-color: ${p => p.theme.tokens.border.neutral.muted};
      border-radius: 50%;
      height: 6px;
      width: 6px;
      position: absolute;
      left: 50%;
      top: 50%;
      transform: translateY(-50%);
    }
  }

  .TraceVerticalConnector {
    position: absolute;
    left: 0;
    top: 0;
    bottom: 0;
    height: 100%;
    width: 2px;
    border-left: 2px solid ${p => p.theme.tokens.border.neutral.muted};

    &.Orphaned {
      border-left: 2px dashed ${p => p.theme.tokens.border.neutral.muted};
    }
  }

  .TraceVerticalLastChildConnector {
    position: absolute;
    left: 0;
    top: 0;
    bottom: 0;
    height: 50%;
    width: 2px;
    border-left: 2px solid ${p => p.theme.tokens.border.neutral.muted};
    border-bottom-left-radius: ${p => p.theme.radius.xs};
  }

  .TraceExpandedVerticalConnector {
    position: absolute;
    bottom: 0;
    height: 50%;
    left: 50%;
    width: 2px;
    border-left: 2px solid ${p => p.theme.tokens.border.neutral.muted};
  }

  .TraceOperation {
    margin-left: ${p => p.theme.space.xs};
    text-overflow: ellipsis;
    white-space: nowrap;
    font-weight: ${p => p.theme.font.weight.sans.medium};
  }

  .TraceEmDash {
    margin-left: ${p => p.theme.space.xs};
  }

  .TraceDescription {
    margin-left: ${p => p.theme.space.xs};
    white-space: nowrap;
    text-overflow: ellipsis;
  }
`;
