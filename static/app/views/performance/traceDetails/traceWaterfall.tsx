import type React from 'react';
import {
  Fragment,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
} from 'react';
import {flushSync} from 'react-dom';
import {useLocation} from 'react-router';
import styled from '@emotion/styled';
import type {Placement} from '@floating-ui/react-dom';
import * as Sentry from '@sentry/react';
import {parseAsFloat, parseAsString, useQueryStates} from 'nuqs';

import {Flex, Stack} from '@sentry/scraps/layout';
import {toast} from '@sentry/scraps/toast';

import {t, tct, tn} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import type {ReplayRecord} from 'sentry/types/replay';
import {trackAnalytics} from 'sentry/utils/analytics';
import {DemoTourElement, DemoTourStep} from 'sentry/utils/demoMode/demoTours';
import type {EventView} from 'sentry/utils/discover/eventView';
import {
  cancelAnimationTimeout,
  requestAnimationTimeout,
} from 'sentry/utils/profiling/hooks/useVirtualizedTree/virtualizedTreeUtils';
import * as qs from 'sentry/utils/url/qs';
import {useApi} from 'sentry/utils/useApi';
import type {DispatchingReducerMiddleware} from 'sentry/utils/useDispatchingReducer';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import type {ReplayTrace} from 'sentry/views/explore/replays/detail/trace/useReplayTraces';

import type {TraceQueryResult} from './traceApi/useTrace';
import type {TraceMetaQueryResults} from './traceApi/useTraceMeta';
import type {TraceRootEventQueryResults} from './traceApi/useTraceRootEvent';
import {TraceDrawer} from './traceDrawer/traceDrawer';
import {TraceLinksNavigation} from './traceLinksNavigation/traceLinksNavigation';
import {hasClockDriftCorrectionFeature} from './traceModels/clockDriftCorrection';
import {TraceTree} from './traceModels/traceTree';
import type {BaseNode} from './traceModels/traceTreeNode/baseNode';
import {
  searchInTraceTreeText,
  searchInTraceTreeTokens,
  type TraceSearchResults,
} from './traceSearch/traceSearchEvaluator';
import {TraceSearchInput} from './traceSearch/traceSearchInput';
import {parseTraceSearch} from './traceSearch/traceTokenConverter';
import {
  useTraceState,
  useTraceStateDispatch,
  useTraceStateEmitter,
} from './traceState/traceStateProvider';
import {Trace} from './trace';
import {traceAnalytics} from './traceAnalytics';
import {TraceExpandCollapseAllButtons} from './traceExpandCollapseAllButtons';
import {TraceOpenInExploreButton} from './traceOpenInExploreButton';
import {
  TracePinnedAttributeContext,
  useTracePinnedAttribute,
} from './tracePinnedAttribute';
import {TracePreferencesDropdown} from './tracePreferencesDropdown';
import {TraceResetZoomButton} from './traceResetZoomButton';
import type {TraceReducer} from './traceState';
import {LARGE_TRACE_SPANS_COUNT, TraceWaterfallState} from './traceWaterfallState';
import {traceGridCssVariables} from './traceWaterfallStyles';
import {useDividerResizeSync} from './useDividerResizeSync';
import {useTraceOnLoad} from './useTraceOnLoad';
import {useTraceQueryParamStateSync} from './useTraceQueryParamStateSync';
import {useTraceScrollToPath, type UseTraceScrollToPath} from './useTraceScrollToPath';
import {useTraceSpaceListeners} from './useTraceSpaceListeners';
import {useTraceTimelineChangeSync} from './useTraceTimelineChangeSync';
import {useTraceWaterfallModels} from './useTraceWaterfallModels';
import {useTraceWaterfallScroll} from './useTraceWaterfallScroll';

// The settings trigger is the toolbar's last item and the search input beside it grows to
// fill, so the trigger always sits flush right. In the narrow Seer embed the 300px menu would
// run past the embed's `overflow: hidden` edge, so let it right-align there instead.
const SEER_EMBED_MENU_FALLBACKS: Placement[] = ['bottom-end'];

// Trees whose clock drift correction was already counted, so a remounted waterfall does not
// count the same trace twice
const clockDriftCorrectionCountedTrees = new WeakSet<TraceTree>();

export type TraceWaterfallSource =
  | 'feedback'
  | 'issues'
  | 'performance'
  | 'replay'
  | 'seer_embed'
  | 'trace_view';

export interface TraceWaterfallProps {
  meta: TraceMetaQueryResults;
  organization: Organization;
  replay: ReplayRecord | null;
  rootEventResults: TraceRootEventQueryResults;
  source: TraceWaterfallSource;
  trace: TraceQueryResult;
  traceEventView: EventView;
  traceSlug: string;
  tree: TraceTree;
  /**
   * Embedded waterfalls (e.g. a Seer response) set this to stop the waterfall reading from and
   * writing to the host page's query string. Without it, clicking a span or typing in the
   * waterfall search rewrites `?node=`/`?search=` on the surrounding page, so several embeds on
   * one page fight over the same params. Pair it with `disableUrlSync` on `TraceStateProvider`,
   * and pass `scrollToNode` to focus a span instead of relying on `?node=`.
   */
  disableUrlSync?: boolean;
  /**
   * Whether the row that `scrollToNode` targets takes keyboard focus on load. Defaults to true.
   * Embeds that share the page with other content set it to false, so loading the waterfall
   * does not pull focus away from whatever the user is doing.
   */
  focusTargetOnLoad?: boolean;
  replayTraces?: ReplayTrace[];
  /**
   * Node to focus on load. Overrides the URL-derived target; must be referentially stable.
   */
  scrollToNode?: UseTraceScrollToPath;
}

// One-shot params that ask the waterfall to scroll to (and zoom into, or just reveal) a node once
// the trace has loaded. The handler removes them after reading them.
const zoomQueryParsers = {
  node: parseAsString,
  revealNode: parseAsString,
  zoomToNode: parseAsString,
  zoomToTimestamp: parseAsFloat,
  zoomToVital: parseAsString,
};

export function TraceWaterfall(props: TraceWaterfallProps) {
  const disableUrlSync = props.disableUrlSync ?? false;
  const focusTargetOnLoad = props.focusTargetOnLoad ?? true;
  const api = useApi();
  const routerLocation = useLocation();
  const navigate = useNavigate();
  const {projects} = useProjects();
  const organization = useOrganization();

  const traceDispatch = useTraceStateDispatch();
  const traceStateEmitter = useTraceStateEmitter();

  const traceState = useTraceState();

  const traceStateRef = useRef(traceState);
  // oxlint-disable-next-line react/refs
  traceStateRef.current = traceState;

  const clockDriftCorrectionEnabled = traceState.preferences.clock_drift_correction;
  useEffect(() => {
    // Without the correction, a trace never has corrected spans, so it can't tell whether the
    // trace needed it
    if (
      props.tree.type !== 'trace' ||
      !clockDriftCorrectionEnabled ||
      !hasClockDriftCorrectionFeature(props.organization) ||
      clockDriftCorrectionCountedTrees.has(props.tree)
    ) {
      return;
    }

    clockDriftCorrectionCountedTrees.add(props.tree);
    Sentry.metrics.count('ui.trace.clock-drift-correction', 1, {
      attributes: {
        corrected: props.tree.clock_drift_correction_count > 0,
        source: props.source,
      },
    });
  }, [props.tree, props.organization, props.source, clockDriftCorrectionEnabled]);

  const {viewManager, traceScheduler, traceView} = useTraceWaterfallModels();
  const {onScrollToNode, scrollRowIntoView} = useTraceWaterfallScroll({
    organization,
    tree: props.tree,
    viewManager,
  });

  const [forceRender, rerender] = useReducer(x => (x + 1) % Number.MAX_SAFE_INTEGER, 0);

  const projectsRef = useRef(projects);
  // oxlint-disable-next-line react/refs
  projectsRef.current = projects;

  const scrollQueueRef = useTraceScrollToPath({
    traceSlug: props.traceSlug,
    // `null` (rather than undefined) keeps the hook from falling back to the host page's
    // `?node=`/`?eventId=`, which may point at a span in a completely different trace.
    scrollToNode: disableUrlSync ? (props.scrollToNode ?? null) : props.scrollToNode,
  });
  const forceRerender = useCallback(() => {
    flushSync(rerender);
  }, []);

  useEffect(() => {
    trackAnalytics('performance_views.trace_view_v1_page_load', {
      organization: props.organization,
      source: props.source,
    });
  }, [props.organization, props.source]);

  const previouslyFocusedNodeRef = useRef<BaseNode | null>(null);
  const previouslyScrolledToNodeRef = useRef<BaseNode | null>(null);

  useEffect(() => {
    if (!props.replayTraces?.length || props.tree?.type !== 'trace') {
      return;
    }

    const cleanup = props.tree.fetchAdditionalTraces({
      api,
      replayTraces: props.replayTraces,
      organization: props.organization,
      urlParams: qs.parse(location.search),
      rerender: forceRerender,
      preferences: traceState.preferences,
    });

    return () => cleanup();
    // eslint-disable-next-line react-hooks/exhaustive-deps, react/exhaustive-effect-dependencies
  }, [props.tree, props.replayTraces]);

  // Initialize the tabs reducer when the tree initializes
  useLayoutEffect(() => {
    return traceDispatch({type: 'set roving count', items: props.tree.list.length - 1});
  }, [props.tree.list.length, traceDispatch]);

  // Initialize the tabs reducer when the tree initializes
  useLayoutEffect(() => {
    if (props.tree.type !== 'trace') {
      return;
    }

    traceDispatch({
      type: 'initialize tabs reducer',
      payload: {
        current_tab: traceStateRef?.current?.tabs?.tabs?.[0] ?? null,
        tabs: [],
        last_clicked_tab: null,
      },
    });
    // We only want to update the tabs when the tree changes
    // eslint-disable-next-line react-hooks/exhaustive-deps, react/exhaustive-effect-dependencies
  }, [props.tree]);

  const searchingRaf = useRef<{id: number | null} | null>(null);
  const cancelTraceSearch = useCallback(() => {
    if (searchingRaf.current?.id) {
      window.cancelAnimationFrame(searchingRaf.current.id);
      searchingRaf.current = null;
    }
  }, []);

  const onTraceSearch = useCallback(
    (
      query: string,
      activeNode: BaseNode | null,
      behavior: 'track result' | 'persist'
    ) => {
      cancelTraceSearch();

      function done([matches, lookup, activeNodeSearchResult]: TraceSearchResults) {
        // If the previous node is still in the results set, we want to keep it
        if (activeNodeSearchResult) {
          traceDispatch({
            type: 'set results',
            results: matches,
            resultsLookup: lookup,
            resultIteratorIndex: activeNodeSearchResult?.resultIteratorIndex,
            resultIndex: activeNodeSearchResult?.resultIndex,
            previousNode: activeNodeSearchResult,
            node: activeNode,
          });
          return;
        }

        if (activeNode && behavior === 'persist') {
          traceDispatch({
            type: 'set results',
            results: matches,
            resultsLookup: lookup,
            resultIteratorIndex: undefined,
            resultIndex: undefined,
            previousNode: null,
            node: activeNode,
          });
          return;
        }

        const resultIndex: number | undefined = matches?.[0]?.index;
        const resultIteratorIndex: number | undefined = matches?.[0] ? 0 : undefined;
        const node: BaseNode | null = matches?.[0]?.value ?? null;

        traceDispatch({
          type: 'set results',
          results: matches,
          resultsLookup: lookup,
          resultIteratorIndex,
          resultIndex,
          previousNode: activeNodeSearchResult,
          node,
        });
      }

      const tokens = parseTraceSearch(query);

      if (tokens) {
        searchingRaf.current = searchInTraceTreeTokens(
          props.tree,
          tokens,
          activeNode,
          done
        );
      } else {
        searchingRaf.current = searchInTraceTreeText(props.tree, query, activeNode, done);
      }
    },
    [traceDispatch, props.tree, cancelTraceSearch]
  );

  // We need to heavily debounce query string updates because the rest of the app is so slow
  // to rerender that it causes the search to drop frames on every keystroke...
  const QUERY_STRING_STATE_DEBOUNCE = 300;
  const queryStringAnimationTimeoutRef = useRef<{id: number} | null>(null);
  const setRowAsFocused = useCallback(
    (
      node: BaseNode | null,
      event: React.MouseEvent<HTMLElement> | null,
      resultsLookup: Map<BaseNode, number>,
      index: number | null,
      debounce: number = QUERY_STRING_STATE_DEBOUNCE
    ) => {
      // sync query string with the clicked node
      if (node) {
        if (!node.canShowDetails) {
          return;
        }

        if (queryStringAnimationTimeoutRef.current) {
          cancelAnimationTimeout(queryStringAnimationTimeoutRef.current);
        }

        if (disableUrlSync) {
          if (resultsLookup.has(node) && typeof index === 'number') {
            traceDispatch({
              type: 'set search iterator index',
              resultIndex: index,
              resultIteratorIndex: resultsLookup.get(node)!,
            });
          }

          traceDispatch({
            type: 'activate tab',
            payload: node,
            pin_previous: event?.metaKey,
          });
          return;
        }

        queryStringAnimationTimeoutRef.current = requestAnimationTimeout(() => {
          const currentQueryStringPath = qs.parse(location.search).node;
          const nextNodePath = node.pathToNode();
          // Updating the query string with the same path is problematic because it causes
          // the entire sentry app to rerender, which is enough to cause jank and drop frames
          if (JSON.stringify(currentQueryStringPath) === JSON.stringify(nextNodePath)) {
            return;
          }
          const {eventId: _eventId, ...query} = qs.parse(location.search);
          navigate(
            {pathname: location.pathname, query: {...query, node: nextNodePath}},
            {replace: true}
          );
          queryStringAnimationTimeoutRef.current = null;
        }, debounce);

        if (resultsLookup.has(node) && typeof index === 'number') {
          traceDispatch({
            type: 'set search iterator index',
            resultIndex: index,
            resultIteratorIndex: resultsLookup.get(node)!,
          });
        }

        traceDispatch({
          type: 'activate tab',
          payload: node,
          pin_previous: event?.metaKey,
        });
      }
    },
    [disableUrlSync, navigate, traceDispatch]
  );

  const onRowClick = useCallback(
    (node: BaseNode, event: React.MouseEvent<HTMLElement>, index: number) => {
      if (!node.canShowDetails) {
        traceDispatch({type: 'set roving index', action_source: 'click', index, node});
        return;
      }

      trackAnalytics('trace.trace_layout.span_row_click', {
        organization,
        num_children: node.children.length,
        type: node.analyticsName(),
        project_platform:
          projects.find(p => p.slug === node.projectSlug)?.platform || 'other',
      });

      if (traceStateRef.current.preferences.drawer.minimized) {
        traceDispatch({type: 'minimize drawer', payload: false});
      }
      setRowAsFocused(node, event, traceStateRef.current.search.resultsLookup, null, 0);

      if (traceStateRef.current.search.resultsLookup.has(node)) {
        const idx = traceStateRef.current.search.resultsLookup.get(node)!;
        traceDispatch({
          type: 'set search iterator index',
          resultIndex: index,
          resultIteratorIndex: idx,
        });
      } else if (traceStateRef.current.search.resultIteratorIndex !== null) {
        traceDispatch({type: 'clear search iterator index'});
      }

      traceDispatch({type: 'set roving index', action_source: 'click', index, node});
    },
    [setRowAsFocused, traceDispatch, organization, projects]
  );

  const onTabScrollToNode = useCallback(
    (node: BaseNode): Promise<BaseNode | null> => {
      return onScrollToNode(node).then(maybeNode => {
        if (maybeNode) {
          if (traceStateRef.current.preferences.drawer.minimized) {
            traceDispatch({type: 'minimize drawer', payload: false});
          }
          setRowAsFocused(
            maybeNode,
            null,
            traceStateRef.current.search.resultsLookup,
            null,
            0
          );
        }

        return maybeNode;
      });
    },
    [onScrollToNode, setRowAsFocused, traceDispatch]
  );

  useEffect(() => {
    if (props.tree.type !== 'trace' || props.meta.status !== 'success') {
      return;
    }

    const traceNode = props.tree.root.children[0];

    // TODO Abdullah Khan: Remove this once /trace-meta/ starts responding
    // with the correct spans count for EAP traces.
    const metaSpanCount = props.meta.data?.spansCount;

    if (traceNode && props.tree.eap_spans_count !== metaSpanCount) {
      Sentry.logger.warn('EAP spans count from /trace/ and /trace-meta/ are not equal', {
        trace_eap_span_count: props.tree.eap_spans_count,
        trace_meta_span_count: metaSpanCount,
      });
    }
  }, [props.tree, props.meta]);

  // Callback that is invoked when the trace loads and reaches its initialied state,
  // that is when the trace tree data and any data that the trace depends on is loaded,
  // but the trace is not yet rendered in the view.
  const onTraceLoad = useCallback(() => {
    const traceNode = props.tree.root.children[0];

    if (!traceNode) {
      throw new Error('Trace is initialized but no trace node is found');
    }

    traceScheduler.dispatch('initialize trace space', [
      props.tree.root.space[0],
      0,
      props.tree.root.space[1],
      1,
    ]);

    // The tree has the data fetched, but does not yet respect the user preferences.
    // We will autogroup and inject missing instrumentation if the preferences are set.
    // and then we will perform a search to find the node the user is interested in.

    if (!disableUrlSync) {
      const query = qs.parse(location.search);
      if (query.fov && typeof query.fov === 'string') {
        viewManager.maybeInitializeTraceViewFromQS(query.fov);
      }
    }

    // Construct the visual representation of the tree
    props.tree.build();

    const eventId = scrollQueueRef.current?.eventId;
    const path = scrollQueueRef.current?.path?.[0];

    const node =
      (path && props.tree.root.findChild(n => n.matchByPath(path))) ||
      (eventId && props.tree.root.findChild(n => n.matchById(eventId))) ||
      null;

    const index = node ? TraceTree.EnforceVisibility(props.tree, node) : -1;

    if (traceStateRef.current.search.query) {
      onTraceSearch(traceStateRef.current.search.query, node, 'persist');
    }

    if (index === -1 || !node) {
      const hasScrollComponent = !!(path || eventId);
      if (hasScrollComponent) {
        Sentry.logger.warn('Failed to scroll to node in trace tree');
      }

      return;
    }

    // At load time, we want to scroll the row into view, but we need to wait for the view
    // to initialize before we can do that. We listen for the 'initialize virtualized list' and scroll
    // to the row in the view if it is not in view yet. If its in the view, then scroll to it immediately.
    traceScheduler.once('initialize virtualized list', () => {
      function onTargetRowMeasure() {
        if (!node || !viewManager.row_measurer.cache.has(node)) {
          return;
        }
        viewManager.row_measurer.off('row measure end', onTargetRowMeasure);
        if (viewManager.isOutsideOfView(node)) {
          viewManager.scrollRowIntoViewHorizontally(node, 0, 48, 'measured');
        }
      }
      viewManager.scrollToRow(index, 'center');
      viewManager.row_measurer.on('row measure end', onTargetRowMeasure);
      previouslyScrolledToNodeRef.current = node;
      if (!focusTargetOnLoad) {
        // Marking the row as already focused skips the focus call in its ref callback.
        previouslyFocusedNodeRef.current = node;
      }

      traceDispatch({type: 'minimize drawer', payload: false});
      setRowAsFocused(node, null, traceStateRef.current.search.resultsLookup, index);
      traceDispatch({type: 'set roving index', node, index, action_source: 'load'});
    });
  }, [
    disableUrlSync,
    setRowAsFocused,
    traceDispatch,
    onTraceSearch,
    viewManager,
    traceScheduler,
    scrollQueueRef,
    props.tree,
    focusTargetOnLoad,
  ]);

  // Setup the middleware for the trace reducer
  useLayoutEffect(() => {
    const beforeTraceNextStateDispatch: DispatchingReducerMiddleware<
      typeof TraceReducer
    >['before next state'] = (prevState, nextState, action) => {
      // This effect is responsible fo syncing the keyboard interactions with the search results,
      // we observe the changes to the roving tab index and search results and react by syncing the state.
      const {node: nextRovingNode, index: nextRovingTabIndex} = nextState.rovingTabIndex;
      const {resultIndex: nextSearchResultIndex} = nextState.search;
      if (
        nextRovingNode &&
        action.type === 'set roving index' &&
        action.action_source !== 'click' &&
        typeof nextRovingTabIndex === 'number' &&
        prevState.rovingTabIndex.node !== nextRovingNode
      ) {
        // When the roving tabIndex updates mark the node as focused and sync search results
        setRowAsFocused(
          nextRovingNode,
          null,
          nextState.search.resultsLookup,
          nextRovingTabIndex
        );
        if (action.type === 'set roving index' && action.action_source === 'keyboard') {
          scrollRowIntoView(nextRovingNode, nextRovingTabIndex, undefined);
        }

        if (nextState.search.resultsLookup.has(nextRovingNode)) {
          const idx = nextState.search.resultsLookup.get(nextRovingNode)!;
          traceDispatch({
            type: 'set search iterator index',
            resultIndex: nextRovingTabIndex,
            resultIteratorIndex: idx,
          });
        } else if (nextState.search.resultIteratorIndex !== null) {
          traceDispatch({type: 'clear search iterator index'});
        }
      } else if (
        typeof nextSearchResultIndex === 'number' &&
        prevState.search.resultIndex !== nextSearchResultIndex &&
        action.type !== 'set search iterator index'
      ) {
        // If the search result index changes, mark the node as focused and scroll it into view
        const nextNode = props.tree.list[nextSearchResultIndex]!;
        setRowAsFocused(
          nextNode,
          null,
          nextState.search.resultsLookup,
          nextSearchResultIndex
        );
        scrollRowIntoView(nextNode, nextSearchResultIndex, 'center if outside');
      }
    };

    traceStateEmitter.on('before next state', beforeTraceNextStateDispatch);

    return () => {
      traceStateEmitter.off('before next state', beforeTraceNextStateDispatch);
    };
  }, [
    props.tree,
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
    onTraceSearch,
    traceStateEmitter,
    traceDispatch,
    setRowAsFocused,
    scrollRowIntoView,
  ]);

  const [traceGridRef, setTraceGridRef] = useState<HTMLElement | null>(null);

  useTraceTimelineChangeSync({tree: props.tree, traceScheduler});

  useTraceSpaceListeners({view: traceView, viewManager, traceScheduler});

  useDividerResizeSync(traceScheduler);

  const onLoadScrollStatus = useTraceOnLoad({
    onTraceLoad,
    // oxlint-disable-next-line react/refs
    pathToNodeOrEventId: scrollQueueRef.current,
    tree: props.tree,
  });

  const pinnedAttribute = useTracePinnedAttribute({
    isLoading: onLoadScrollStatus === 'pending',
    enabled: props.source === 'performance' && !disableUrlSync,
    traceSlug: props.traceSlug,
    tree: props.tree,
    manager: viewManager,
  });

  const [zoomQuery, setZoomQuery] = useQueryStates(zoomQueryParsers, {
    history: 'replace',
  });
  const handledZoomQueryRef = useRef<string | null>(null);
  useEffect(() => {
    if (disableUrlSync) {
      return;
    }

    // `node` is only read when a trace loads, so links into the already open trace (e.g. Seer's
    // "View span") pass their target as `revealNode` instead.
    const {zoomToNode, zoomToTimestamp, zoomToVital} = zoomQuery;
    const revealNode = zoomToNode ? null : zoomQuery.revealNode;
    const targetPath = zoomToNode ?? revealNode;
    if (!targetPath) {
      handledZoomQueryRef.current = null;
      return;
    }

    if (
      onLoadScrollStatus !== 'success' ||
      handledZoomQueryRef.current === routerLocation.search
    ) {
      return;
    }
    handledZoomQueryRef.current = routerLocation.search;

    const node = props.tree.root.findChild(candidate =>
      candidate.matchByPath(targetPath as TraceTree.NodePath)
    );

    void setZoomQuery({
      zoomToNode: null,
      zoomToTimestamp: null,
      zoomToVital: null,
      revealNode: null,
      ...(revealNode ? {node: revealNode} : {}),
    });

    if (!node) {
      return;
    }

    void onTabScrollToNode(node);
    if (revealNode) {
      return;
    }
    if (zoomToTimestamp !== null && Number.isFinite(zoomToTimestamp)) {
      viewManager.onZoomToVital(zoomToTimestamp, zoomToVital ?? `${zoomToTimestamp}`);
    } else {
      viewManager.onZoomIntoSpace(node.space);
    }
  }, [
    disableUrlSync,
    onLoadScrollStatus,
    onTabScrollToNode,
    props.tree,
    routerLocation.search,
    setZoomQuery,
    viewManager,
    zoomQuery,
  ]);

  // Sync part of the state with the URL
  const traceQueryStateSync = useMemo(() => {
    return {search: traceState.search.query};
  }, [traceState.search.query]);
  useTraceQueryParamStateSync(traceQueryStateSync, {disabled: disableUrlSync});

  const onAutogroupChange = useCallback(() => {
    const value = !traceState.preferences.autogroup.parent;

    if (value) {
      let autogroupCount = 0;
      autogroupCount += TraceTree.AutogroupSiblingSpanNodes(props.tree.root, {
        organization: props.organization,
      });
      autogroupCount += TraceTree.AutogroupDirectChildrenSpanNodes(props.tree.root);
      toast.success(
        autogroupCount > 0
          ? tct('Autogrouping enabled, detected [count] autogrouping spans', {
              count: autogroupCount,
            })
          : t('Autogrouping enabled')
      );
    } else {
      let removeCount = 0;
      removeCount += TraceTree.RemoveSiblingAutogroupNodes(props.tree.root);
      removeCount += TraceTree.RemoveDirectChildrenAutogroupNodes(props.tree.root);

      toast.success(
        removeCount > 0
          ? tct('Autogrouping disabled, removed [count] autogroup spans', {
              count: removeCount,
            })
          : t('Autogrouping disabled')
      );
    }

    traceAnalytics.trackAutogroupingPreferenceChange(props.organization, value);
    props.tree.rebuild();
    traceDispatch({type: 'set autogrouping', payload: value});
  }, [traceDispatch, traceState.preferences.autogroup, props.tree, props.organization]);

  const onMissingInstrumentationChange = useCallback(() => {
    const value = !traceState.preferences.missing_instrumentation;
    if (value) {
      const missingInstrumentationCount = TraceTree.DetectMissingInstrumentation(
        props.tree.root
      );
      toast.success(
        missingInstrumentationCount > 0
          ? tct(
              'Missing instrumentation enabled, found [count] missing instrumentation spans',
              {count: missingInstrumentationCount}
            )
          : t('Missing instrumentation enabled')
      );
    } else {
      const removeCount = TraceTree.RemoveMissingInstrumentationNodes(props.tree.root);
      toast.success(
        removeCount > 0
          ? tct(
              'Missing instrumentation disabled, removed [count] missing instrumentation spans',
              {count: removeCount}
            )
          : t('Missing instrumentation disabled')
      );
    }

    traceAnalytics.trackMissingInstrumentationPreferenceChange(props.organization, value);
    props.tree.rebuild();
    traceDispatch({type: 'set missing instrumentation', payload: value});
  }, [
    traceDispatch,
    traceState.preferences.missing_instrumentation,
    props.tree,
    props.organization,
  ]);

  const onClockDriftCorrectionChange = useCallback(() => {
    const value = !traceState.preferences.clock_drift_correction;
    const count = props.tree.setClockDriftCorrection(value, {
      organization: props.organization,
      preferences: traceState.preferences,
    });

    toast.success(
      value
        ? count > 0
          ? tn(
              'Clock drift correction enabled, adjusted %s span',
              'Clock drift correction enabled, adjusted %s spans',
              count
            )
          : t('Clock drift correction enabled')
        : t('Clock drift correction disabled')
    );

    traceAnalytics.trackClockDriftCorrectionPreferenceChange(props.organization, value);
    props.tree.rebuild();
    traceDispatch({type: 'set clock drift correction', payload: value});
  }, [traceDispatch, traceState.preferences, props.tree, props.organization]);

  const onCompressedTimelineChange = useCallback(() => {
    const value = !traceState.preferences.compressed_timeline;

    toast.success(
      value ? t('Compressed timeline enabled') : t('Compressed timeline disabled')
    );
    traceAnalytics.trackCompressedTimelinePreferenceChange(props.organization, value);
    traceDispatch({type: 'set compressed timeline', payload: value});
  }, [traceDispatch, traceState.preferences.compressed_timeline, props.organization]);

  const onExpandAll = useCallback(() => {
    const changed = TraceTree.ExpandAll(props.tree);
    traceAnalytics.trackExpandCollapseAll(props.organization, 'expand', changed);
    if (!changed) {
      return;
    }
    // Search results store list indices, which every expanded row shifts.
    const {query, node} = traceStateRef.current.search;
    if (query) {
      onTraceSearch(query, node, 'persist');
    }
    rerender();
  }, [props.tree, props.organization, onTraceSearch]);

  const onCollapseAll = useCallback(() => {
    const changed = TraceTree.CollapseAll(props.tree);
    traceAnalytics.trackExpandCollapseAll(props.organization, 'collapse', changed);
    if (!changed) {
      return;
    }
    // Searching expands the rows of every match, which would undo the collapse,
    // so clear the search instead of leaving results that point at hidden rows.
    // A search still running from an earlier frame would expand them too.
    cancelTraceSearch();
    if (traceStateRef.current.search.query) {
      traceDispatch({type: 'clear query'});
    }
    // Only the trace roots remain, so a deep scroll position would show no rows.
    viewManager.scrollToRow(0, 'top');
    viewManager.animateScrollColumnTo(0, 0);
    // A focused row that is now hidden would leave arrow keys moving from a row
    // that isn't on screen. This resets only the roving index, so the drawer
    // keeps showing the selected span.
    const rovingNode = traceStateRef.current.rovingTabIndex.node;
    const firstRow = props.tree.list[0];
    if (rovingNode && firstRow && !props.tree.list.includes(rovingNode)) {
      traceDispatch({
        type: 'initialize roving reducer',
        index: 0,
        node: firstRow,
        items: props.tree.list.length - 1,
      });
    }
    rerender();
  }, [props.tree, props.organization, traceDispatch, viewManager, cancelTraceSearch]);

  let waterfallTraceId: string | undefined = props.traceSlug;
  if (props.source === 'replay') {
    waterfallTraceId = undefined;
  }

  // On the standalone trace page these two moved into the page-title crumb.
  // Embedded waterfalls (issues, replay) have no such crumb, so they keep them.
  const showToolbarTraceActions =
    props.source !== 'performance' && props.source !== 'seer_embed';

  return (
    <TracePinnedAttributeContext value={pinnedAttribute}>
      <Stack flex={1}>
        <Flex gap="md">
          <TraceSearchInput onTraceSearch={onTraceSearch} />
          {showToolbarTraceActions && (
            <Fragment>
              <TraceLinksNavigation
                rootEventResults={props.rootEventResults}
                source={props.source}
              />
              <TraceOpenInExploreButton
                traceSlug={props.traceSlug}
                traceEventView={props.traceEventView}
                source={props.source}
                replayId={props.replay?.id}
              />
            </Fragment>
          )}
          <TraceResetZoomButton
            viewManager={viewManager}
            organization={props.organization}
          />
          {props.source === 'performance' &&
            props.tree.type === 'trace' &&
            onLoadScrollStatus === 'success' && (
              <TraceExpandCollapseAllButtons
                disabled={
                  Math.max(
                    props.meta.data?.spansCount ?? 0,
                    props.tree.eap_spans_count
                  ) >= LARGE_TRACE_SPANS_COUNT
                }
                onExpandAll={onExpandAll}
                onCollapseAll={onCollapseAll}
              />
            )}
          <TracePreferencesDropdown
            fallbackPlacements={
              props.source === 'seer_embed' ? SEER_EMBED_MENU_FALLBACKS : undefined
            }
            rootEventResults={props.rootEventResults}
            autogroup={
              traceState.preferences.autogroup.parent &&
              traceState.preferences.autogroup.sibling
            }
            compressedTimeline={traceState.preferences.compressed_timeline}
            clockDriftCorrection={traceState.preferences.clock_drift_correction}
            clockDriftCorrectionCount={props.tree.clock_drift_correction_count}
            missingInstrumentation={traceState.preferences.missing_instrumentation}
            onAutogroupChange={onAutogroupChange}
            onClockDriftCorrectionChange={onClockDriftCorrectionChange}
            onCompressedTimelineChange={onCompressedTimelineChange}
            onMissingInstrumentationChange={onMissingInstrumentationChange}
          />
        </Flex>
        <TraceGrid layout={traceState.preferences.layout} ref={setTraceGridRef}>
          <DemoTourElement
            id={DemoTourStep.PERFORMANCE_SPAN_TREE}
            title={t('Trace Waterfall')}
            description={t(
              `Trace Waterfall offers a detailed look at traces for debugging slow services and errors.
            Each span represents a single operation or function call in the trace.
            Expanding a span will display sub-spans, and clicking on a span will display more details about the span.`
            )}
          >
            {tourProps => (
              <div {...tourProps}>
                <Trace
                  trace={props.tree}
                  rerender={rerender}
                  trace_id={waterfallTraceId}
                  onRowClick={onRowClick}
                  onScrollToNode={onTabScrollToNode}
                  previouslyFocusedNodeRef={previouslyFocusedNodeRef}
                  manager={viewManager}
                  scheduler={traceScheduler}
                  forceRerender={forceRender}
                  isLoading={
                    props.tree.type === 'loading' || onLoadScrollStatus === 'pending'
                  }
                />
              </div>
            )}
          </DemoTourElement>

          {props.tree.type === 'loading' || onLoadScrollStatus === 'pending' ? (
            <TraceWaterfallState.Loading trace={props.trace} />
          ) : props.tree.type === 'error' ? (
            <TraceWaterfallState.Error
              trace={props.trace}
              spansCount={
                props.source === 'replay' ? undefined : props.meta.data?.spansCount
              }
            />
          ) : props.tree.type === 'empty' ? (
            <TraceWaterfallState.Empty
              showCrossEventHelp={props.source === 'performance'}
            />
          ) : null}

          <TraceDrawer
            trace={props.tree}
            traceId={props.traceSlug}
            traceGridRef={traceGridRef}
            manager={viewManager}
            scheduler={traceScheduler}
            onTabScrollToNode={onTabScrollToNode}
          />
        </TraceGrid>
      </Stack>
    </TracePinnedAttributeContext>
  );
}

export const TraceGrid = styled('div')<{
  layout: 'drawer bottom' | 'drawer left' | 'drawer right';
}>`
  ${traceGridCssVariables}

  background-color: ${p => p.theme.tokens.background.primary};
  border: 1px solid ${p => p.theme.tokens.border.primary};
  flex: 1 1 100%;
  display: grid;
  overflow: hidden;
  position: relative;

  /* false positive for grid layout */
  /* stylelint-disable */
  grid-template-areas: ${p =>
    p.layout === 'drawer bottom'
      ? `
      'trace'
      'drawer'
      `
      : p.layout === 'drawer left'
        ? "'drawer trace'"
        : "'trace drawer'"};
  grid-template-columns: ${p =>
    p.layout === 'drawer bottom'
      ? '1fr'
      : p.layout === 'drawer left'
        ? 'min-content 1fr'
        : '1fr min-content'};
  grid-template-rows: 1fr auto;
  border-radius: ${p => p.theme.radius.md};
`;
