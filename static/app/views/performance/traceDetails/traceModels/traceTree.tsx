import {SEARCH_PAGE__SERVER_RENDERING__TYPE} from '@sentry/conventions/attributes/search';
import * as Sentry from '@sentry/react';
import type {Location} from 'history';

import type {Client} from 'sentry/api';
import type {Level, Measurement} from 'sentry/types/event';
import type {Organization} from 'sentry/types/organization';
import type {HydratedReplayRecord} from 'sentry/types/replay';
import {TraceItemDataset} from 'sentry/types/traceItem';
import * as qs from 'sentry/utils/url/qs';
import type {OurLogsResponseItem} from 'sentry/views/explore/logs/types';
import type {ReplayTrace} from 'sentry/views/explore/replays/detail/trace/useReplayTraces';
import {
  getServerRenderingType,
  getStaticPart,
  type StaticPart,
} from 'sentry/views/performance/traceDetails/serverRendering/serverRendering';
import type {
  TraceError as TraceErrorType,
  TracePerformanceIssue as TracePerformanceIssueType,
} from 'sentry/views/performance/traceDetails/traceApi/types';
import {
  getServerTraceLink,
  type LinkedTraces,
  type ServerTraceLink,
} from 'sentry/views/performance/traceDetails/traceApi/useLinkedServerTraces';
import {getTraceQueryParams} from 'sentry/views/performance/traceDetails/traceApi/useTrace';
import type {WebVitalMetricRow} from 'sentry/views/performance/traceDetails/traceApi/useTraceWebVitalMetrics';
import {isBrowserRequestNode} from 'sentry/views/performance/traceDetails/traceApi/utils';
import {
  isCollapsedNode,
  isEAPError,
  isEAPSpan,
  isEAPSpanNode,
  isMissingInstrumentationNode,
  isParentAutogroupedNode,
  isSiblingAutogroupedNode,
  isTraceError,
  isUptimeCheck,
} from 'sentry/views/performance/traceDetails/traceGuards';
import type {TraceTreePreferences} from 'sentry/views/performance/traceDetails/traceState/tracePreferences';

import type {BaseNode, TraceTreeNodeExtra} from './traceTreeNode/baseNode';
import {EapSpanNode} from './traceTreeNode/eapSpanNode';
import {ErrorNode} from './traceTreeNode/errorNode';
import {LinkedTraceNode} from './traceTreeNode/linkedTraceNode';
import {NoInstrumentationNode} from './traceTreeNode/noInstrumentationNode';
import {ParentAutogroupNode} from './traceTreeNode/parentAutogroupNode';
import {RootNode} from './traceTreeNode/rootNode';
import {ServerRenderNode} from './traceTreeNode/serverRenderNode';
import {SiblingAutogroupNode} from './traceTreeNode/siblingAutogroupNode';
import {TraceNode} from './traceTreeNode/traceNode';
import {UptimeCheckNode} from './traceTreeNode/uptimeCheckNode';
import {traceChronologicalSort} from './traceTreeNode/utils';
import {
  applyClockDriftCorrection,
  getRecordedSubtreeSpace,
  hasClockDriftCorrectionFeature,
  removeClockDriftCorrection,
} from './clockDriftCorrection';
import {makeExampleTraceData} from './makeExampleTraceData';
import {
  collectTraceMeasurements,
  collectWebVitalMetrics,
  type RENDERABLE_MEASUREMENTS,
  omitWebVitalMeasurements,
} from './traceTree.measurements';
import {TraceTreeEventDispatcher} from './traceTreeEventDispatcher';
import {
  getVisibleParent,
  getNodeDepth,
  isLastVisibleChild,
  getNodeConnectors,
} from './traceTreeTraversal';

/**
 *
 * This file implements the tree data structure that is used to represent a trace.
 *
 * The trace is represented as a tree with different node value types (transaction, span, etc)
 * Each tree node contains a reference to its parent and a list of references to its children,
 * as well as a reference to the value that the node holds. Each node also contains
 * some meta data and state about the node, such as if it is expanded or zoomed in. The benefit
 * of abstracting parts of the UI state is that the tree will persist user actions such as expanding
 * or collapsing nodes which would have otherwise been lost when individual nodes are remounted in the tree.
 *
 * Each tree holds a list reference, which is a live reference to a flattened representation
 * of the tree (used to render the tree in the UI). Since the list is mutable (and we want to keep it that way for performance
 * reasons as we want to support mutations on traces with ~100k+ nodes), callers need to manage reactivity themselves.
 *
 * An alternative, but not recommended approach is to call build() on the tree after each mutation,
 * which will iterate over all of the children and build a fresh list reference.
 *
 * The tree supports autogrouping of spans vertically or as siblings. When that happens, a autogrouped node of either a vertical or
 * sibling type is inserted as an intermediary node. In the vertical case, the autogrouped node
 * holds the reference to the head and tail of the autogrouped sequence. In the sibling case, the autogrouped node
 * holds a reference to the children that are part of the autogrouped sequence. When expanding and collapsing these nodes,
 * the tree perform a reference swap to either point to the head (when expanded) or tail (when collapsed) of the autogrouped sequence.
 *
 * In vertical grouping case, the following happens:
 *
 * - root                                              - root
 *  - trace                                             - trace
 *  |- transaction                                       |- transaction
 *   |- span 1   <-|  these become autogrouped             |- autogrouped (head=span1, tail=span3, children points to children of tail)
 *    |- span 2    |- as they are inserted into             |- other span (parent points to autogrouped node)
 *     |- span 3 <-|  the tree.
 *      |- other span
 *
 * When the autogrouped node is expanded the UI needs to show the entire collapsed chain, so we swap the tail children to point
 * back to the tail, and have autogrouped node point to its head as the children.
 *
 * - root                                                             - root
 *  - trace                                                            - trace
 *  |- transaction                                                     |- transaction
 *   |- autogrouped (head=span1, tail=span3) <- when expanding          |- autogrouped (head=span1, tail=span3, children points to head)
 *    | other span (paren points to autogrouped)                         |- span 1 (head)
 *                                                                        |- span 2
 *                                                                         |- span 3 (tail)
 *                                                                          |- other span (children of tail, parent points to tail)
 */

export declare namespace TraceTree {
  interface TraceTreeEvents {
    ['trace timeline change']: (view: [number, number]) => void;
  }

  type EAPError = {
    event_id: string;
    event_type: 'error';
    issue_id: number;
    level: Level;
    project_id: number;
    project_slug: string;
    start_timestamp: number;
    transaction: string;
    description?: string;
  };

  type EAPOccurrence = {
    culprit: string;
    description: string;
    event_id: string;
    event_type: 'occurrence';
    issue_id: number;
    issue_type: number;
    level: Level;
    project_id: number;
    project_slug: string;
    start_timestamp: number;
    transaction: string;
    short_id?: string;
  };

  type EAPSpan = {
    children: EAPSpan[];
    duration: number;
    end_timestamp: number;
    errors: EAPError[];
    event_id: string;
    event_type: 'span';
    is_transaction: boolean;
    name: string;
    occurrences: EAPOccurrence[];
    op: string;
    parent_span_id: string | null;
    profile_id: string;
    profiler_id: string;
    project_id: number;
    project_slug: string;
    sdk_name: string;
    start_timestamp: number;
    transaction: string;
    transaction_id: string;
    additional_attributes?: Record<string, number | string>;
    links?: Array<{
      itemId: string;
      traceId: string;
      attributes?: Array<{name: string; value: unknown}>;
      sampled?: boolean;
    }>;
    browser_web_vital?: Record<string, number>;
    description?: string;
    measurements?: Record<string, number>;
    mobile_app_vital?: Record<string, number>;
  };

  type UptimeCheck = {
    children: EAPSpan[];
    duration: number;
    end_timestamp: number;
    errors: EAPError[];
    event_id: string;
    event_type: 'uptime_check';
    name: string;
    occurrences: EAPOccurrence[];
    op: string;
    project_id: number;
    project_slug: string;
    start_timestamp: number;
    transaction: string;
    transaction_id: string;
    additional_attributes?: Record<string, number | string>;
    description?: string;
  };

  type UptimeCheckTiming = {
    duration: number;
    end_timestamp: number;
    event_id: string;
    event_type: 'uptime_check_timing';
    op: string;
    start_timestamp: number;
    description?: string;
  };

  type EAPTrace = Array<EAPSpan | EAPError | UptimeCheck>;

  type TraceError = TraceErrorType;
  type TraceErrorIssue = TraceError | EAPError;

  type TracePerformanceIssue = TracePerformanceIssueType;
  type TraceOccurrence = TracePerformanceIssue | EAPOccurrence;

  type TraceIssue = TraceErrorIssue | TraceOccurrence;

  type RepresentativeTraceEvent = {
    dataset: TraceItemDataset | null;
    event: BaseNode | OurLogsResponseItem | null;
  };

  type Profile = {profile_id: string} | {profiler_id: string};
  type Project = {slug: string};
  type Root = null;

  // All possible node value types
  type NodeValue =
    | EAPTrace
    | TraceError
    | EAPError
    | EAPSpan
    | UptimeCheck
    | UptimeCheckTiming
    | MissingInstrumentationSpan
    | ServerRenderPlaceholder
    | LinkedTracePlaceholder
    | SiblingAutogroup
    | ChildrenAutogroup
    | CollapsedNode
    | Root;

  interface CollapsedNode {
    type: 'collapsed';
  }

  // Node types
  interface MissingInstrumentationSpan {
    start_timestamp: number;
    timestamp: number;
    type: 'missing_instrumentation';
  }

  /** Placeholder for the server spans of a reused page, which are in another trace. */
  interface ServerRenderPlaceholder {
    /** From the document request. It orders the row, but is not when the render ran. */
    end_timestamp: number;
    part: StaticPart;
    start_timestamp: number;
    type: 'server_render_placeholder';
  }

  /**
   * Boundary row for a trace that a span links to, e.g. the server trace that handled a
   * pageload's document request (`sentry.link.type: server_trace`). Its children are the spans
   * of the linked trace, placed on this trace's timeline.
   */
  interface LinkedTracePlaceholder {
    end_timestamp: number;
    link_type: 'server_trace';
    sampled: boolean;
    span_id: string;
    start_timestamp: number;
    status: 'loaded' | 'not_sampled' | 'not_found' | 'error';
    trace_id: string;
    type: 'linked_trace';
    root_name?: string;
    root_op?: string;
    span_count?: number;
  }

  interface BaseAutogroup {
    op: string;
    span_id: string;
    description?: string;
    name?: string;
  }

  interface SiblingAutogroup extends BaseAutogroup {
    autogrouped_by: {description: string; op: string};
    type: 'sibling_autogroup';
  }

  interface ChildrenAutogroup extends BaseAutogroup {
    autogrouped_by: {op: string};
    type: 'children_autogroup';
  }

  // All possible node types
  type Node = BaseNode;

  type NodeType =
    | 'span'
    | 'ag'
    | 'trace'
    | 'ms'
    | 'sr'
    | 'lt'
    | 'error'
    | 'empty'
    | 'uptime-check'
    | 'uptime-check-timing'
    | 'collapsed'
    | 'root';
  type NodePath = `${NodeType}-${string}`;

  type OpsBreakdown = Array<{count: number; op: string}>;

  type Indicator = {
    duration: number;
    label: string;
    measurement: Measurement;
    node: BaseNode;
    poor: boolean;
    start: number;
    type: keyof typeof RENDERABLE_MEASUREMENTS;
    score?: number;
  };

  type CollectedVital = {
    key: string;
    measurement: Measurement;
    node: BaseNode;
    score?: number;
    timestamp?: number;
  };
}

export enum TraceShape {
  ONE_ROOT = 'one_root',
  NO_ROOT = 'no_root',
  BROWSER_MULTIPLE_ROOTS = 'browser_multiple_roots',
  MULTIPLE_ROOTS = 'multiple_roots',
  BROKEN_SUBTRACES = 'broken_subtraces',
  ONLY_ERRORS = 'only_errors',
  EMPTY_TRACE = 'empty_trace',
}

function fetchTrace(
  api: Client,
  params: {orgSlug: string; query: string; traceId: string}
): Promise<TraceTree.EAPTrace> {
  return api.requestPromise(
    `/organizations/${params.orgSlug}/trace/${params.traceId}/?${params.query}`
  );
}

export class TraceTree extends TraceTreeEventDispatcher {
  collapsed_nodes = 0;
  eap_spans_count = 0;
  /**
   * The number of server spans moved to correct for clock drift, along with their subtrees.
   */
  clock_drift_correction_count = 0;
  projects = new Map<number, TraceTree.Project>();

  type: 'loading' | 'empty' | 'error' | 'trace' = 'trace';
  root: RootNode = new RootNode(null, null, null);

  vital_types = new Set<'web' | 'mobile'>();
  vitals = new Map<BaseNode, TraceTree.CollectedVital[]>();

  profiled_events = new Set<BaseNode>();
  indicators: TraceTree.Indicator[] = [];

  list: BaseNode[] = [];

  /**
   * The start and end of the replay the trace belongs to, in milliseconds. The trace space always
   * covers it.
   */
  replay_bounds: [start: number, end: number] | null = null;

  /**
   * The range the spans of the trace were recorded in. Clock drift correction can move spans out
   * of it, so the root space no longer covers them. Query data stored with the spans by this range.
   */
  recorded_space: [start: number, duration: number] = [0, 0];

  static MISSING_INSTRUMENTATION_THRESHOLD_MS = 100;

  static Empty() {
    const tree = new TraceTree().build();
    tree.type = 'empty';
    return tree;
  }

  static Loading(organization: Organization): TraceTree {
    const trace = TraceTree.FromTrace(makeExampleTraceData(), {
      replay: null,
      organization,
    });
    trace.type = 'loading';
    trace.build();
    return trace;
  }

  static ErrorState(organization: Organization): TraceTree {
    const trace = TraceTree.FromTrace(makeExampleTraceData(), {
      replay: null,
      organization,
    });
    trace.type = 'error';
    trace.build();
    return trace;
  }

  static ApplyPreferences(
    root: BaseNode,
    options: {organization: Organization; preferences?: TraceTreePreferences}
  ): void {
    if (options?.preferences?.missing_instrumentation) {
      TraceTree.DetectMissingInstrumentation(root);
    }

    if (options?.preferences?.autogroup.parent) {
      TraceTree.AutogroupDirectChildrenSpanNodes(root);
    }

    if (options?.preferences?.autogroup.sibling) {
      TraceTree.AutogroupSiblingSpanNodes(root, {organization: options.organization});
    }
  }

  static FromTrace(
    trace: TraceTree.EAPTrace,
    options: {
      organization: Organization;
      replay: HydratedReplayRecord | null;
      preferences?: TraceTreePreferences;
      // This is used to track the traceslug associated with a trace in a replay.
      // This is necessary because a replay has multiple traces and the current ui requires
      // us to merge them into one trace. We still need to keep track of the original traceSlug
      // to be able to fetch the correct trace-item details from EAP, in the trace drawer.
      replayTraceSlug?: string;
      webVitalMetrics?: WebVitalMetricRow[];
      /** Traces linked from spans of this trace, see LinkedTraceNode. */
      linkedTraces?: LinkedTraces;
    }
  ): TraceTree {
    const tree = new TraceTree();

    const traceNode = new TraceNode(tree.root, trace, {
      organization: options.organization,
      replayTraceSlug: options.replayTraceSlug,
    });

    // Track visited event_ids to prevent cycles during tree construction.
    // Cyclic nodes are skipped and logged for debugging.
    const visitedIds = new Set<string>();

    const baseExtra: TraceTreeNodeExtra = {
      organization: options.organization,
      replayTraceSlug: options.replayTraceSlug,
    };

    function visit(
      parent: BaseNode,
      value: TraceTree.EAPSpan | TraceTree.EAPError | TraceTree.UptimeCheck,
      extra: TraceTreeNodeExtra = baseExtra
    ) {
      const nodeId = 'event_id' in value ? value.event_id : undefined;
      if (nodeId && visitedIds.has(nodeId)) {
        Sentry.logger.warn('Cycle detected in trace tree structure', {nodeId});
        return;
      }
      if (nodeId) {
        visitedIds.add(nodeId);
      }

      tree.projects.set(value.project_id, {slug: value.project_slug});

      let node: BaseNode;

      if (isEAPSpan(value)) {
        node = new EapSpanNode(parent, value, extra, 'append');

        tree.eap_spans_count++;

        // We only want to add transactions as profiled events.
        if ((node as EapSpanNode).value.is_transaction && node.hasProfiles) {
          tree.profiled_events.add(node);
        }
      } else if (isUptimeCheck(value)) {
        node = new UptimeCheckNode(parent, value, extra);
      } else {
        node = new ErrorNode(parent, value, extra);
      }

      if (!node.expanded) {
        tree.collapsed_nodes++;
      }

      if (node.value && 'children' in node.value) {
        for (const child of node.value.children) {
          visit(node, child, extra);
        }
        // Sort once per parent. Re-sorting after each insertion is quadratic on wide traces.
        if (node.children.length > 1) {
          node.children.sort(traceChronologicalSort);
        }
      }
    }

    const sortedTrace = trace.toSorted((a, b) => a.start_timestamp - b.start_timestamp);
    for (const item of sortedTrace) {
      visit(traceNode, item);
    }

    // The pageload starts its own trace and links the server trace that handled its document
    // request from the `browser.request` span. Show that trace in place, under the link.
    if (options.linkedTraces) {
      const sources: Array<[EapSpanNode, ServerTraceLink]> = [];
      traceNode.forEachChild(c => {
        if (isEAPSpanNode(c) && isBrowserRequestNode(c)) {
          const link = getServerTraceLink(c.value);
          if (link) {
            sources.push([c, link]);
          }
        }
      });

      for (const [source, link] of sources) {
        const result = options.linkedTraces.get(link.traceId);
        const items =
          result?.status === 'loaded' && result.data.length > 0 ? result.data : null;
        const spans = (items ?? []).filter(isEAPSpan);

        let start = Number.POSITIVE_INFINITY;
        let end = Number.NEGATIVE_INFINITY;
        let spanCount = 0;
        // Child segments can outlast their parent (e.g. Next.js http.server under middleware).
        const measure = (span: TraceTree.EAPSpan) => {
          spanCount++;
          start = Math.min(start, span.start_timestamp);
          end = Math.max(end, span.end_timestamp);
          span.children.filter(isEAPSpan).forEach(measure);
        };
        spans.forEach(measure);
        // The link points at the span that handled the request. It is not always the root,
        // e.g. Next.js middleware is the root of the server trace.
        const findLinked = (list: TraceTree.EAPSpan[]): TraceTree.EAPSpan | undefined => {
          for (const span of list) {
            if (span.event_id === link.spanId) {
              return span;
            }
            const found = findLinked(span.children.filter(isEAPSpan));
            if (found) {
              return found;
            }
          }
          return undefined;
        };
        const root = findLinked(spans) ?? spans[0];

        const status: TraceTree.LinkedTracePlaceholder['status'] = link.sampled
          ? items
            ? 'loaded'
            : result?.status === 'error'
              ? 'error'
              : 'not_found'
          : 'not_sampled';

        const linkedExtra: TraceTreeNodeExtra = {
          organization: options.organization,
          replayTraceSlug: link.traceId,
          linkedTraceId: link.traceId,
        };

        const linkedNode = new LinkedTraceNode(
          source,
          {
            type: 'linked_trace',
            link_type: 'server_trace',
            trace_id: link.traceId,
            span_id: link.spanId,
            sampled: link.sampled,
            status,
            start_timestamp: Number.isFinite(start)
              ? start
              : (source.startTimestamp ?? 0),
            end_timestamp: Number.isFinite(end) ? end : (source.endTimestamp ?? 0),
            root_name: root ? root.description || root.name : undefined,
            root_op: root?.op,
            span_count: items ? spanCount : undefined,
          },
          linkedExtra
        );
        source.children.unshift(linkedNode);

        for (const item of (items ?? []).toSorted(
          (a, b) => a.start_timestamp - b.start_timestamp
        )) {
          visit(linkedNode, item, linkedExtra);
        }
        linkedNode.children.sort(traceChronologicalSort);
      }
    }

    // Runs before we compute the trace space, so it does not stretch to where the misaligned
    // spans were recorded, and after the pageload swap, so it sees the same tree as a later toggle.
    if (
      options.preferences?.clock_drift_correction &&
      hasClockDriftCorrectionFeature(options.organization)
    ) {
      tree.clock_drift_correction_count = applyClockDriftCorrection(tree.root);
    }

    // At this point, the tree is built, we need  iterate over it again to collect all of the
    // measurements, web vitals, errors and perf issues.
    traceNode.forEachChild(c => {
      for (const error of c.errors) {
        traceNode.errors.add(error);
      }

      for (const occurrence of c.occurrences) {
        traceNode.occurrences.add(occurrence);
      }

      if (c.value && 'measurements' in c.value) {
        tree.indicators = tree.indicators.concat(
          collectTraceMeasurements(
            tree,
            c,
            traceNode.traceOrigin || c.space[0],
            // With trace metrics, the web vitals come from them instead.
            options.webVitalMetrics
              ? omitWebVitalMeasurements(c.measurements)
              : c.measurements,
            tree.vitals,
            tree.vital_types
          )
        );
      }
    });

    if (options.webVitalMetrics?.length) {
      // The trace space is computed after this, as the web vital markers can extend it
      let traceStart = Number.POSITIVE_INFINITY;
      traceNode.forEachChild(c => {
        traceStart = Math.min(traceStart, c.space[0]);
      });
      collectWebVitalMetrics(tree, traceNode, options.webVitalMetrics, traceStart);
    }

    // The sum of all durations of traces that exist under a replay is not always
    // equal to the duration of the replay. We need to adjust the traceview bounds
    // to ensure that we can see the max of the replay duration and the sum(trace durations). This way, we
    // can ensure that the replay timestamp indicators are always visible in the traceview along with all spans from the traces.
    if (options.replay) {
      tree.replay_bounds = [
        options.replay.started_at.getTime(),
        options.replay.finished_at.getTime(),
      ];
    }

    tree.refreshTraceSpace();

    tree.indicators.sort((a, b) => a.start - b.start);

    TraceTree.AddServerRenderPlaceholders(tree.root);

    TraceTree.ApplyPreferences(tree.root, options);

    // Construction-time reads can cache summaries before clock correction and tree mutations.
    tree.root.invalidateSubtreeVisibleState();

    return tree;
  }

  /**
   * Computes the trace space from its nodes, indicators and replay, e.g. again after clock drift
   * correction moved some of the nodes.
   */
  refreshTraceSpace(): void {
    let start = Number.POSITIVE_INFINITY;
    let end = Number.NEGATIVE_INFINITY;

    const include = (node: BaseNode) => {
      start = Math.min(start, node.space[0]);
      end = Math.max(end, node.space[0] + node.space[1]);
    };
    for (const traceNode of this.root.children) {
      traceNode.forEachChild(include);
    }

    for (const indicator of this.indicators) {
      start = Math.min(start, indicator.start);
      end = Math.max(end, indicator.start);
    }

    if (this.replay_bounds) {
      start = Math.min(start, this.replay_bounds[0]);
      end = Math.max(end, this.replay_bounds[1]);
    }

    // Space needs a start and end, if we don't have one we can't construct a timeline.
    if (!Number.isFinite(start)) {
      start = 0;
    }
    if (!Number.isFinite(end)) {
      end = 0;
    }

    const changed = this.root.space[0] !== start || this.root.space[1] !== end - start;

    this.root.space = [start, end - start];
    for (const traceNode of this.root.children) {
      traceNode.space = [start, end - start];
    }
    this.recorded_space =
      this.clock_drift_correction_count > 0
        ? getRecordedSubtreeSpace(this.root)
        : [start, end - start];

    if (changed) {
      this.dispatch('trace timeline change', this.root.space);
    }
  }

  /**
   * Applies or removes clock drift correction. Autogroups and missing instrumentation spans derive
   * their spaces from the spans it moves, so they are taken out and added back once the spans are
   * in place. Returns the number of corrected spans.
   */
  setClockDriftCorrection(
    enabled: boolean,
    options: {organization: Organization; preferences: TraceTreePreferences}
  ): number {
    const {autogroup, missing_instrumentation} = options.preferences;

    if (autogroup.sibling) {
      TraceTree.RemoveSiblingAutogroupNodes(this.root);
    }
    if (autogroup.parent) {
      TraceTree.RemoveDirectChildrenAutogroupNodes(this.root);
    }
    if (missing_instrumentation) {
      TraceTree.RemoveMissingInstrumentationNodes(this.root);
    }

    // Always start from the recorded spaces, so enabling the correction twice, e.g. when the
    // preference has not updated yet, does not correct already corrected spans
    removeClockDriftCorrection(this.root);
    this.clock_drift_correction_count = enabled
      ? applyClockDriftCorrection(this.root)
      : 0;

    TraceTree.ApplyPreferences(this.root, options);

    this.refreshTraceSpace();

    return this.clock_drift_correction_count;
  }

  appendTree(tree: TraceTree) {
    const baseTraceNode = this.root.children[0];
    const additionalTraceNode = tree.root.children[0];

    if (!baseTraceNode || !additionalTraceNode) {
      throw new Error('No trace node found in tree');
    }

    for (const child of additionalTraceNode.children) {
      child.parent = baseTraceNode;
      baseTraceNode.children.push(child);
    }

    for (const error of additionalTraceNode.errors) {
      baseTraceNode.errors.add(error);
    }

    for (const occurrence of additionalTraceNode.occurrences) {
      baseTraceNode.occurrences.add(occurrence);
    }

    for (const profiledEvent of tree.profiled_events) {
      this.profiled_events.add(profiledEvent);
    }

    this.clock_drift_correction_count += tree.clock_drift_correction_count;

    for (const [node, vitals] of tree.vitals) {
      this.vitals.set(node, vitals);
    }

    for (const [node, _] of tree.vitals) {
      if (
        baseTraceNode.space?.[0] &&
        node.value &&
        'start_timestamp' in node.value &&
        'measurements' in node.value
      ) {
        tree.indicators = tree.indicators.concat(
          collectTraceMeasurements(
            tree,
            node,
            baseTraceNode.traceOrigin || baseTraceNode.space[0],
            node.measurements,
            this.vitals,
            this.vital_types
          )
        );
      }
    }

    // Appending siblings changes connector paths throughout the last trace subtree.
    const last = this.root.children[this.root.children.length - 1]!;
    last.invalidateSubtreeVisibleState();

    const previousStart = this.root.space[0];
    const previousDuration = this.root.space[1];
    const previousEnd = previousStart + previousDuration;
    const newEnd = tree.root.space[0] + tree.root.space[1];

    this.root.space[0] = Math.min(tree.root.space[0], this.root.space[0]);
    this.root.space[1] = Math.max(
      previousEnd - this.root.space[0],
      newEnd - this.root.space[0]
    );

    if (previousStart !== this.root.space[0] || previousDuration !== this.root.space[1]) {
      this.dispatch('trace timeline change', this.root.space);
    }

    const recordedStart = Math.min(this.recorded_space[0], tree.recorded_space[0]);
    const recordedEnd = Math.max(
      this.recorded_space[0] + this.recorded_space[1],
      tree.recorded_space[0] + tree.recorded_space[1]
    );
    this.recorded_space = [recordedStart, recordedEnd - recordedStart];

    for (const child of tree.root.children) {
      this.list = this.list.concat(child.visibleChildren);
    }
  }

  /**
   * Adds a placeholder to each pageload with `page.server_rendering.type`, first
   * under its document request (or the pageload), where the server spans would be.
   */
  static AddServerRenderPlaceholders(root: BaseNode): void {
    // Collect first, so the traversal does not visit the inserted nodes.
    const pageloads: EapSpanNode[] = [];
    root.forEachChild(child => {
      if (isEAPSpanNode(child) && child.op === 'pageload') {
        pageloads.push(child);
      }
    });

    for (const pageload of pageloads) {
      const type = getServerRenderingType(
        pageload.value.additional_attributes?.[SEARCH_PAGE__SERVER_RENDERING__TYPE]
      );
      if (!type) {
        continue;
      }

      const documentRequest = pageload.children.find(isBrowserRequestNode);
      const parent = documentRequest ?? pageload;
      const startTimestamp = parent.startTimestamp ?? 0;
      const placeholder = new ServerRenderNode(
        pageload,
        parent,
        {
          type: 'server_render_placeholder',
          part: getStaticPart(type),
          start_timestamp: startTimestamp,
          end_timestamp: documentRequest?.endTimestamp ?? startTimestamp,
        },
        pageload.extra
      );
      parent.children.unshift(placeholder);
    }
  }

  static DetectMissingInstrumentation(root: BaseNode): number {
    let previous: BaseNode | null = null;
    let missingInstrumentationCount = 0;

    root.forEachChild(child => {
      const childSdkName = child.sdkName;
      const previousSdkName = previous ? previous.sdkName : undefined;

      if (
        previous &&
        child &&
        previous.allowNoInstrumentationNodes &&
        child.allowNoInstrumentationNodes &&
        shouldAddMissingInstrumentationSpan(childSdkName) &&
        shouldAddMissingInstrumentationSpan(previousSdkName) &&
        child.space[0] - previous.space[0] - previous.space[1] >=
          TraceTree.MISSING_INSTRUMENTATION_THRESHOLD_MS
      ) {
        const node = new NoInstrumentationNode(
          previous,
          child,
          child.parent,
          {
            type: 'missing_instrumentation',
            start_timestamp: previous.endTimestamp!,
            timestamp: child.startTimestamp!,
          },
          null
        );
        missingInstrumentationCount++;

        if (child.parent === previous) {
          // The tree is dfs iterated, so it can only ever be the first child
          previous.children.splice(0, 0, node);
          node.parent = previous;
        } else {
          const childIndex = child.parent?.children.indexOf(child) ?? -1;
          if (childIndex === -1) {
            Sentry.logger.error('Detecting missing instrumentation failed');
            return;
          }

          child.parent?.children.splice(childIndex, 0, node);
        }

        previous = node;
        return;
      }

      previous = child;
    });

    return missingInstrumentationCount;
  }

  // We can just filter out the missing instrumentation
  // nodes as they never have any children that require remapping
  static RemoveMissingInstrumentationNodes(root: BaseNode): number {
    let removeCount = 0;

    TraceTree.Filter(root, node => {
      if (isMissingInstrumentationNode(node)) {
        removeCount++;
        return false;
      }
      return true;
    });

    return removeCount;
  }

  static AutogroupDirectChildrenSpanNodes(root: BaseNode): number {
    const queue = [root];
    let autogroupCount = 0;

    while (queue.length > 0) {
      const node = queue.pop()!;

      if (!node.canAutogroup || node.children.length > 1) {
        for (const child of node.children) {
          queue.push(child);
        }
        continue;
      }

      const head = node;
      let tail = node;
      let groupMatchCount = 0;

      let errors: TraceTree.TraceErrorIssue[] = [];
      let occurrences: TraceTree.TraceOccurrence[] = [];

      let start = head.space[0];
      let end = head.space[0] + head.space[1];

      while (
        tail?.children.length === 1 &&
        tail.children[0]!.canAutogroup &&
        // skip `op: default` spans as `default` is added to op-less spans:
        tail.children[0]!.op !== 'default' &&
        // skip gen_ai spans from autogrouping
        !tail.children[0]!.op?.startsWith('gen_ai') &&
        tail.children[0]!.op === head.op
      ) {
        start = Math.min(start, tail.space[0]);
        end = Math.max(end, tail.space[0] + tail.space[1]);

        errors = errors.concat(Array.from(tail.errors));
        occurrences = occurrences.concat(Array.from(tail.occurrences));

        groupMatchCount++;
        tail = tail.children[0]!;
      }

      if (groupMatchCount < 1) {
        for (const child of head.children) {
          queue.push(child);
        }
        continue;
      }

      if (!node.parent) {
        throw new Error('Parent node is missing, this should be unreachable code');
      }

      const children = node.parent.children;

      const index = children.indexOf(node);
      if (index === -1) {
        throw new Error('Node is not a child of its parent');
      }

      const autoGroupedNode = new ParentAutogroupNode(
        node.parent,
        {
          type: 'children_autogroup',
          span_id: head.id ?? '',
          op: head.op ?? '',
          description: head.description ?? '',
          autogrouped_by: {
            op: head.value && 'op' in head.value ? (head.value.op ?? '') : '',
          },
        },
        null,
        head,
        tail
      );

      // An expanded group shows the chain and a collapsed one shows the tail's
      // children, so a span collapsed before grouping would drop rows.
      for (let chainNode = head; chainNode !== tail; chainNode = chainNode.children[0]!) {
        chainNode.expanded = true;
      }
      tail.expanded = true;

      autogroupCount++;
      children[index] = autoGroupedNode;

      autoGroupedNode.children = tail.children;
      autoGroupedNode.head.parent = autoGroupedNode;
      autoGroupedNode.groupCount = groupMatchCount + 1;

      // Checking the tail node for errors as it is not included in the grouping
      // while loop, but is hidden when the autogrouped node is collapsed
      errors = errors.concat(Array.from(tail.errors));
      occurrences = occurrences.concat(Array.from(tail.occurrences));

      start = Math.min(start, tail.space[0]);
      end = Math.max(end, tail.space[0] + tail.space[1]);

      autoGroupedNode.space = [start, end - start];
      autoGroupedNode.clockDriftOffsetMs = head.clockDriftOffsetMs;
      autoGroupedNode.errors = new Set(errors);
      autoGroupedNode.occurrences = new Set(occurrences);

      for (const c of tail.children) {
        c.parent = autoGroupedNode;
        queue.push(c);
      }
    }

    return autogroupCount;
  }

  static RemoveDirectChildrenAutogroupNodes(root: BaseNode): number {
    let removeCount = 0;

    root.forEachChild(node => {
      if (isParentAutogroupedNode(node)) {
        const index = node.parent?.children.indexOf(node) ?? -1;
        if (!node.parent || index === -1) {
          Sentry.captureException('Removing direct children autogroup nodes failed');
          return;
        }

        removeCount++;
        node.parent.children[index] = node.head;
        // Head of parent now points to the parent of autogrouped node
        node.head.parent = node.parent;
        // All children now point to the tail of the autogrouped node
        for (const child of node.tail.children) {
          child.parent = node.tail;
        }
      }
    });

    return removeCount;
  }

  static AutogroupSiblingSpanNodes(
    root: BaseNode,
    options: {organization: Organization}
  ): number {
    const queue = [root];
    let autogroupCount = 0;

    while (queue.length > 0) {
      const node = queue.pop()!;

      queue.push(...node.getNextTraversalNodes());

      if (node.children.length < 5) {
        continue;
      }

      let index = 0;
      let matchCount = 0;

      while (index < node.children.length) {
        // Skip until we find a span candidate
        if (!node.children[index]!.canAutogroup) {
          index++;
          matchCount = 0;
          continue;
        }

        const current = node.children[index]!;
        const next = node.children[index + 1];

        if (
          next &&
          next.canAutogroup &&
          current.canAutogroup &&
          next.children.length === 0 &&
          current.children.length === 0 &&
          // skip `op: default` spans as `default` is added to op-less spans
          next.op !== 'default' &&
          // skip gen_ai spans from autogrouping
          !next.op?.startsWith('gen_ai') &&
          next.op === current.op &&
          next.description === current.description
          // next.value.description === current.value.description
        ) {
          // console.log('are matching');
          matchCount++;
          // If the next node is the last node in the list, we keep iterating
          if (index + 1 < node.children.length) {
            index++;
            continue;
          }
        }

        if (matchCount >= 4) {
          const autoGroupedNode = new SiblingAutogroupNode(
            node,
            {
              type: 'sibling_autogroup',
              span_id: current.id ?? '',
              op: current.op ?? '',
              description: current.description,
              autogrouped_by: {
                op: current.op ?? '',
                description: current.description ?? '',
              },
            },
            {organization: options.organization}
          );

          autogroupCount++;
          autoGroupedNode.groupCount = matchCount + 1;

          const start = index - matchCount;

          let start_timestamp = Number.POSITIVE_INFINITY;
          let timestamp = Number.NEGATIVE_INFINITY;

          for (let j = start; j < start + matchCount + 1; j++) {
            const child = node.children[j]!;

            start_timestamp = Math.min(start_timestamp, node.children[j]!.space[0]);
            timestamp = Math.max(
              timestamp,
              node.children[j]!.space[0] + node.children[j]!.space[1]
            );

            if (node.children[j]!.errors.size > 0) {
              for (const error of child.errors) {
                autoGroupedNode.errors.add(error);
              }
            }

            if (node.children[j]!.occurrences.size > 0) {
              for (const occurrence of node.children[j]!.occurrences) {
                autoGroupedNode.occurrences.add(occurrence);
              }
            }

            autoGroupedNode.children.push(node.children[j]!);
            node.children[j]!.parent = autoGroupedNode;
          }

          autoGroupedNode.space = [start_timestamp, timestamp - start_timestamp];
          autoGroupedNode.clockDriftOffsetMs = current.clockDriftOffsetMs;

          node.children.splice(start, matchCount + 1, autoGroupedNode);
          index = start + 1;
          matchCount = 0;
        } else {
          index++;
          matchCount = 0;
        }
      }
    }

    return autogroupCount;
  }

  static RemoveSiblingAutogroupNodes(root: BaseNode): number {
    let removeCount = 0;
    root.forEachChild(node => {
      if (isSiblingAutogroupedNode(node)) {
        removeCount++;
        const index = node.parent?.children.indexOf(node) ?? -1;
        if (!node.parent || index === -1) {
          Sentry.captureException('Removing sibling autogroup nodes failed');
          return;
        }

        node.parent.children.splice(index, 1, ...node.children);

        for (const child of node.children) {
          child.parent = node.parent;
        }
      }
    });

    return removeCount;
  }

  // Removes node and all its children from the tree
  static Filter(node: BaseNode, predicate: (node: BaseNode) => boolean): BaseNode {
    const queue = [node];

    while (queue.length) {
      const next = queue.pop()!;

      next.children = next.children.filter(c => {
        if (predicate(c)) {
          queue.push(c);
          return true;
        }
        return false;
      });
    }

    return node;
  }

  static EnforceVisibility(tree: TraceTree, node: BaseNode): number {
    let index = tree.list.indexOf(node);

    if (node && index === -1) {
      const ancestors: BaseNode[] = [];
      let parent = node.parent;
      while (parent) {
        ancestors.push(parent);
        parent = parent.parent;
      }

      for (const ancestor of ancestors.toReversed()) {
        ancestor.expand(true, tree);
        index = tree.list.indexOf(node);
        if (index !== -1) {
          break;
        }
      }
    }

    return index;
  }

  /**
   * Expands every node. Autogroups keep their state because grouping is
   * controlled by its own preference. Returns whether any node changed.
   */
  static ExpandAll(tree: TraceTree): boolean {
    return setAllExpanded(tree, true);
  }

  /**
   * Collapses every node, including hidden ones, so only the trace roots stay
   * visible and expanding a node later reveals a single level. Autogroups keep
   * their state. Returns whether any node changed.
   */
  static CollapseAll(tree: TraceTree): boolean {
    return setAllExpanded(tree, false);
  }

  static ExpandToEventID(
    tree: TraceTree,
    eventId: string,
    _options?: unknown
  ): Promise<void> {
    const node = tree.root.findChild(n => n.matchById(eventId));

    if (!node) {
      return Promise.resolve();
    }

    return TraceTree.ExpandToPath(tree, node.pathToNode());
  }

  static ExpandToPath(
    tree: TraceTree,
    scrollQueue: TraceTree.NodePath[],
    _options?: unknown
  ): Promise<void> {
    for (const path of scrollQueue) {
      const node = tree.root.findChild(candidate => candidate.matchByPath(path));
      if (!node) {
        continue;
      }

      const ancestors: BaseNode[] = [];
      let parent = node.parent;
      while (parent && !parent.isRootNodeChild()) {
        ancestors.push(parent);
        parent = parent.parent;
      }

      for (const ancestor of ancestors.toReversed()) {
        ancestor.expand(true, tree);
      }
    }

    return Promise.resolve();
  }

  // Only supports parent/child swaps (the only ones we need)
  // E.g. needed for swapping SSR spans: https://github.com/getsentry/rfcs/blob/main/text/0138-achieving-order-between-pageload-and-srr-spans.md
  static Swap({
    parent,
    child,
    reason,
  }: {
    child: BaseNode;
    parent: BaseNode;
    reason: BaseNode['reparent_reason'];
  }) {
    const commonRoot = parent.parent!;
    const parentIndex = commonRoot.children.indexOf(parent);

    if (!commonRoot || parentIndex === -1) {
      throw new Error('Cannot find common parent');
    }

    TraceTree.Filter(commonRoot, c => c !== child);
    parent.parent = null;
    child.parent = null;

    // Insert child into parent
    commonRoot.children[parentIndex] = child;
    child.children.push(parent);

    child.parent = commonRoot;
    parent.parent = child;

    child.reparent_reason = reason;
    parent.reparent_reason = reason;

    // We need to sort the children of the child node as the swap may have broken the chronological order
    child.children.sort(traceChronologicalSort);
  }

  /**
   * Return a lazily calculated depth of the node in the tree.
   * Root node has a value of -1 as it is abstract.
   */
  static depth(node: BaseNode): number {
    return getNodeDepth(node);
  }

  static VisibleParent(node: BaseNode): BaseNode | null {
    return getVisibleParent(node);
  }

  static IsLastVisibleChild(node: BaseNode): boolean {
    return isLastVisibleChild(node);
  }

  static ConnectorsTo(node: BaseNode): number[] {
    return getNodeConnectors(node);
  }

  toList(): BaseNode[] {
    this.list = this.root.visibleChildren;
    return this.list;
  }

  rebuild() {
    this.root.invalidateSubtreeVisibleState();
    this.list = this.toList();
    return this;
  }

  build() {
    this.list = this.toList();
    return this;
  }

  get shape(): TraceShape {
    const trace = this.root.children[0];
    if (!trace) {
      return TraceShape.EMPTY_TRACE;
    }

    const traceStats = {
      javascript_root_count: 0,
      orphan_errors_count: 0,
      orphan_spans_count: 0,
      roots_count: 0,
    };

    trace.children.forEach(node => {
      if (isRootEvent(node.value)) {
        traceStats.roots_count++;

        if (isJavascriptSDKEvent(node.value)) {
          traceStats.javascript_root_count++;
        }
      } else {
        if (isTraceError(node.value) || isEAPError(node.value)) {
          traceStats.orphan_errors_count++;
        } else {
          traceStats.orphan_spans_count++;
        }
      }
    });

    if (traceStats.roots_count === 0) {
      if (traceStats.orphan_spans_count > 0) {
        return TraceShape.NO_ROOT;
      }

      if (traceStats.orphan_errors_count > 0) {
        return TraceShape.ONLY_ERRORS;
      }

      return TraceShape.EMPTY_TRACE;
    }

    if (traceStats.roots_count === 1) {
      if (traceStats.orphan_spans_count > 0) {
        return TraceShape.BROKEN_SUBTRACES;
      }

      return TraceShape.ONE_ROOT;
    }

    if (traceStats.roots_count > 1) {
      if (traceStats.javascript_root_count > 0) {
        return TraceShape.BROWSER_MULTIPLE_ROOTS;
      }

      return TraceShape.MULTIPLE_ROOTS;
    }

    throw new Error('Not a valid trace');
  }

  findRepresentativeTraceNode({
    logs,
  }: {
    logs: OurLogsResponseItem[] | undefined;
  }): {
    dataset: TraceItemDataset | null;
    event: BaseNode | OurLogsResponseItem | null;
  } | null {
    const hasLogs = logs && logs.length > 0;
    if (this.type === 'empty' && hasLogs) {
      return {event: logs[0]!, dataset: TraceItemDataset.LOGS};
    }

    const traceNode = this.root.children[0];

    if (this.type !== 'trace' || !traceNode) {
      return null;
    }

    let preferredRootEvent: BaseNode | null = null;
    let firstRootEvent: BaseNode | null = null;
    let candidateEvent: BaseNode | null = null;
    let firstEvent: BaseNode | null = null;

    for (const node of traceNode.children) {
      if (isRootEvent(node.value)) {
        if (!firstRootEvent) {
          firstRootEvent = node;
        }

        if (hasPreferredOp(node)) {
          preferredRootEvent = node;
          break;
        }
        // Otherwise we keep looking for a root eap transaction. If we don't find one, we use other roots, like standalone spans.
        continue;
      } else if (
        // If we haven't found a root transaction, but we found a candidate transaction
        // with an op that we care about, we can use it for the title. We keep looking for
        // a root.
        !candidateEvent &&
        hasPreferredOp(node)
      ) {
        candidateEvent = node;
        continue;
      } else if (!firstEvent) {
        // If we haven't found a root or candidate transaction, we can use the first transaction
        // in the trace for the title.
        firstEvent = node;
      }
    }

    const event = preferredRootEvent ?? firstRootEvent ?? candidateEvent ?? firstEvent;
    return {event, dataset: event?.traceItemDataset ?? null};
  }

  fetchAdditionalTraces(options: {
    api: Client;
    filters: any;
    organization: Organization;
    replayTraces: ReplayTrace[];
    rerender: () => void;
    urlParams: Location['query'];
    preferences?: TraceTreePreferences;
  }): () => void {
    let cancelled = false;
    const {organization, api, urlParams, filters, rerender, replayTraces} = options;
    const clonedTraceIds = [...replayTraces];

    const root = this.root.children[0];
    if (!(root instanceof TraceNode)) {
      throw new Error('No trace node found in tree');
    }
    root.fetchStatus = 'loading';
    rerender();

    (async () => {
      while (clonedTraceIds.length > 0) {
        const batch = clonedTraceIds.splice(0, 3);
        const results = await Promise.allSettled(
          batch.map(batchTraceData => {
            return fetchTrace(api, {
              orgSlug: organization.slug,
              query: qs.stringify(
                getTraceQueryParams(urlParams, filters.selection, {
                  timestamp: batchTraceData.timestamp,
                })
              ),
              traceId: batchTraceData.traceSlug,
            });
          })
        );

        if (cancelled) {
          return;
        }

        results.forEach((result, index) => {
          const traceSlug = batch[index]?.traceSlug;
          // Ignoring the error case for now
          if (result.status === 'fulfilled') {
            this.appendTree(
              TraceTree.FromTrace(result.value, {
                replay: null,
                preferences: options.preferences,
                replayTraceSlug: traceSlug,
                organization,
              })
            );
            rerender();
          }
        });
      }

      root.fetchStatus = 'idle';
      rerender();
    })();

    return () => {
      root.fetchStatus = 'idle';
      cancelled = true;
    };
  }

  /**
   * Prints the tree in a human readable format, useful for debugging and testing
   */
  print() {
    // eslint-disable-next-line no-console
    console.log(this.serialize());
  }

  serialize() {
    return (
      '\n' +
      this.list
        .map(trace => printTraceTreeNode(trace, 0))
        .filter(Boolean)
        .join('\n') +
      '\n'
    );
  }
}

function printTraceTreeNode(node: BaseNode, offset: number): string {
  // +1 because we may be printing from the root which is -1 indexed
  const padding = '  '.repeat(TraceTree.depth(node) + offset);
  return padding + node.printNode();
}

const CANDIDATE_TRACE_TITLE_OPS = ['pageload', 'navigation', 'ui.load'];

/**
 * Prefer "special" root events over generic root events when generating a title
 * for the waterfall view. Picking these improves contextual navigation for linked
 * traces, resulting in more meaningful waterfall titles.
 */
function hasPreferredOp(node: BaseNode): boolean {
  const op = node.op;
  return !!op && CANDIDATE_TRACE_TITLE_OPS.includes(op);
}

function shouldAddMissingInstrumentationSpan(sdk: string | undefined): boolean {
  if (!sdk) {
    return true;
  }
  if (sdk.length < 'sentry.javascript.'.length) {
    return true;
  }

  switch (sdk.toLowerCase()) {
    case 'sentry.javascript.browser':
    case 'sentry.javascript.react':
    case 'sentry.javascript.gatsby':
    case 'sentry.javascript.ember':
    case 'sentry.javascript.vue':
    case 'sentry.javascript.angular':
    case 'sentry.javascript.angular-ivy':
    case 'sentry.javascript.nextjs':
    case 'sentry.javascript.nuxt':
    case 'sentry.javascript.electron':
    case 'sentry.javascript.remix':
    case 'sentry.javascript.svelte':
    case 'sentry.javascript.sveltekit':
    case 'sentry.javascript.react-native':
    case 'sentry.javascript.astro':
      return false;
    case undefined:
      return true;
    default:
      return true;
  }
}

function isJavascriptSDKEvent(value: TraceTree.NodeValue): boolean {
  return (
    !!value &&
    'sdk_name' in value &&
    /javascript|angular|astro|backbone|ember|gatsby|nextjs|react|remix|svelte|vue/.test(
      value.sdk_name
    )
  );
}

function isRootEvent(value: TraceTree.NodeValue): boolean {
  // Root events has no parent_span_id
  return !!value && 'parent_span_id' in value && value.parent_span_id === null;
}

// Sets the state of every node in one pass and rebuilds the list once.
// Toggling nodes one by one splices the list for each node, which is quadratic
// on large traces.
function setAllExpanded(tree: TraceTree, expanding: boolean): boolean {
  let changed = false;
  // The spans from head to tail of a parent autogroup stay expanded either way:
  // an expanded group shows the chain and a collapsed one shows the tail's
  // children, so a collapsed span in the chain drops rows when the group is toggled.
  const autogroupChains = new Set<BaseNode>();

  // forEachChild visits a node before its children, and reads the children
  // after the callback, which sees any reparenting that setExpanded does.
  tree.root.forEachChild(node => {
    if (isParentAutogroupedNode(node)) {
      let chainNode: BaseNode | undefined = node.head;
      while (chainNode) {
        autogroupChains.add(chainNode);
        chainNode = chainNode === node.tail ? undefined : chainNode.children[0];
      }
    } else if (autogroupChains.has(node)) {
      changed = node.setExpanded(true) || changed;
    } else if (
      node.children.length > 0 &&
      !isSiblingAutogroupedNode(node) &&
      !isCollapsedNode(node)
    ) {
      changed = node.setExpanded(expanding) || changed;
    }
  });

  if (changed) {
    tree.rebuild();
  }
  return changed;
}
