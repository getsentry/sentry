import type {Theme} from '@emotion/react';

import {pickBarColor} from 'sentry/components/performance/waterfall/utils';
import type {Level, Measurement} from 'sentry/types/event';
import type {Organization} from 'sentry/types/organization';
import type {TraceItemDataset} from 'sentry/types/traceItem';
import {getAttributeValue} from 'sentry/utils/fields/getAttributeValue';
import type {TraceMetaQueryResults} from 'sentry/views/performance/traceDetails/traceApi/useTraceMeta';
import {isEAPSpanNode} from 'sentry/views/performance/traceDetails/traceGuards';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import type {TraceRowProps} from 'sentry/views/performance/traceDetails/traceRow/traceRow';

import type {EapSpanNode} from './eapSpanNode';

export interface TraceTreeNodeExtra {
  organization: Organization;
  meta?: TraceMetaQueryResults['data'] | null;
  // This is used to track the traceslug associated with a trace in a replay.
  // This is necessary because a replay has multiple traces and the current ui requires
  // us to merge them into one trace. We still need to keep track of the original traceSlug
  // to be able to fetch the correct trace-item details from EAP, in the trace drawer.
  replayTraceSlug?: string;
  /**
   * Set on the spans of a linked trace that is shown inside this trace (see LinkedTraceNode),
   * so the waterfall can mark them as belonging to another trace.
   */
  linkedTraceId?: string;
}

export abstract class BaseNode<T extends TraceTree.NodeValue = TraceTree.NodeValue> {
  abstract id: string;

  abstract type: TraceTree.NodeType;

  /**
   * The parent node of this node.
   */
  parent: BaseNode | null = null;

  /**
   * The reason why this node was reparented.
   */
  reparent_reason: 'pageload server handler' | null = null;

  /**
   * The value of the node.
   */
  value: T;

  /**
   * Whether this node is expanded.
   */
  expanded = true;

  /**
   * Whether this should be considered when detecting no instrumentation between spans.
   */
  allowNoInstrumentationNodes = false;

  /**
   * Whether this node can be autogrouped.
   */
  canAutogroup = false;

  /**
   * Can show details in the trace drawer.
   */
  canShowDetails = true;

  /**
   * The errors associated with the node.
   */
  errors = new Set<TraceTree.TraceErrorIssue>();

  /**
   * The occurrences associated with the node, mainly performance issues.
   */
  occurrences = new Set<TraceTree.TraceOccurrence>();

  /**
   * The space associated with the node. The first value is the start timestamp in milliseconds,
   * the second value is the duration in milliseconds.
   */
  space: [number, number] = [0, 0];

  /**
   * How far `space` was moved to correct for clock drift between a client and a server, in
   * milliseconds. Raw timestamps (e.g. of issues) need this added to line up with `space`.
   */
  clockDriftOffsetMs = 0;

  /**
   * Whether the node is the root of a server subtree that was moved into the client span that made
   * the request. Its children moved along with it, but are not roots themselves.
   */
  isClockDriftCorrectionRoot = false;

  /**
   * The children of the node.
   */
  children: BaseNode[] = [];

  /**
   * The depth of the node. Useful for determining the node's position in the tree.
   */
  depth: number | undefined;

  /**
   * The connectors of the node. Used to render connecting lines between nodes.
   */
  connectors: number[] | undefined;

  /**
   * The parent node in the current visible tree.
   */
  visibleParent: BaseNode | null | undefined;

  /**
   * The extra options for the node. Examples include the organization to check for enabled features.
   */
  extra: TraceTreeNodeExtra | null;

  /**
   * Whether the node is an EAP event.
   */
  isEAPEvent = false;

  /**
   * The dataset used to fetch the details for the item. If not provided we fetch from nodestore.
   */
  traceItemDataset: TraceItemDataset | null = null;

  /**
   * The priority of the node in when we find multiple nodes matching the same search query.
   */
  searchPriority = 0;

  /**
   * The maximum severity of the node's issues.
   */
  private _max_severity: Level | undefined;

  constructor(parent: BaseNode | null, value: T, extra: TraceTreeNodeExtra | null) {
    this.parent = parent;
    this.value = value;
    this.extra = extra;

    if (value) {
      if (
        'end_timestamp' in value &&
        typeof value.end_timestamp === 'number' &&
        'start_timestamp' in value &&
        typeof value.start_timestamp === 'number'
      ) {
        this.space = [
          value.start_timestamp * 1e3,
          (value.end_timestamp - value.start_timestamp) * 1e3,
        ];
      } else if (
        value &&
        'end_timestamp' in value &&
        typeof value.end_timestamp === 'number'
      ) {
        this.space = [value.end_timestamp * 1e3, 0];
      } else if (
        value &&
        'start_timestamp' in value &&
        typeof value.start_timestamp === 'number'
      ) {
        this.space = [value.start_timestamp * 1e3, 0];
      }

      if ('errors' in value && Array.isArray(value.errors)) {
        value.errors.forEach(error => this.errors.add(error));
      }

      if ('occurrences' in value && Array.isArray(value.occurrences)) {
        value.occurrences.forEach(occurrence => this.occurrences.add(occurrence));
      }
    }
  }

  get op(): string | undefined {
    return this.value && 'op' in this.value ? this.value.op : undefined;
  }

  get projectSlug(): string | undefined {
    return this.value && 'project_slug' in this.value
      ? this.value.project_slug
      : undefined;
  }

  get profileId(): string | undefined {
    return this.value && 'profile_id' in this.value
      ? this.value.profile_id?.trim() || undefined
      : undefined;
  }

  get profilerId(): string | undefined {
    return this.value && 'profiler_id' in this.value
      ? this.value.profiler_id?.trim() || undefined
      : undefined;
  }

  get projectId(): number | undefined {
    return this.value && 'project_id' in this.value ? this.value.project_id : undefined;
  }

  get description(): string | undefined {
    return this.value && 'description' in this.value ? this.value.description : undefined;
  }

  get startTimestamp(): number | undefined {
    return this.value && 'start_timestamp' in this.value
      ? this.value.start_timestamp
      : undefined;
  }

  get endTimestamp(): number | undefined {
    return this.value && 'end_timestamp' in this.value
      ? this.value.end_timestamp
      : undefined;
  }

  get sdkName(): string | undefined {
    return this.value && 'sdk_name' in this.value ? this.value.sdk_name : undefined;
  }

  get uniqueErrorIssues(): TraceTree.TraceErrorIssue[] {
    const unique: TraceTree.TraceErrorIssue[] = [];
    const seenIssues = new Set<number>();

    for (const error of this.errors) {
      if (seenIssues.has(error.issue_id)) {
        continue;
      }
      seenIssues.add(error.issue_id);
      unique.push(error);
    }

    return unique;
  }

  get uniqueOccurrenceIssues(): TraceTree.TraceOccurrence[] {
    const unique: TraceTree.TraceOccurrence[] = [];
    const seenIssues = new Set<number>();

    for (const issue of this.occurrences) {
      if (seenIssues.has(issue.issue_id)) {
        continue;
      }
      seenIssues.add(issue.issue_id);
      unique.push(issue);
    }

    return unique;
  }

  get uniqueIssues(): TraceTree.TraceIssue[] {
    return [...this.uniqueErrorIssues, ...this.uniqueOccurrenceIssues];
  }

  get hasErrors(): boolean {
    return this.errors.size > 0;
  }

  get hasHttpError(): boolean {
    return false;
  }

  get hasProfiles(): boolean {
    return !!(this.profileId || this.profilerId);
  }

  get hasOccurrences(): boolean {
    return this.occurrences.size > 0;
  }

  get hasIssues(): boolean {
    return this.hasErrors || this.hasOccurrences;
  }

  get visibleChildren(): BaseNode[] {
    const queue = this.directVisibleChildren.toReversed();
    const visibleChildren: BaseNode[] = [];
    const visited = new Set<BaseNode>([this]);

    while (queue.length > 0) {
      const node = queue.pop()!;

      // Cycle detection: skip already-visited nodes
      if (visited.has(node)) {
        continue;
      }
      visited.add(node);

      visibleChildren.push(node);

      // A collapsed transaction computes this list by walking its subtree.
      // Read it once and push in reverse to preserve display order.
      const children = node.directVisibleChildren;
      for (let i = children.length - 1; i >= 0; i--) {
        queue.push(children[i]!);
      }
    }

    return visibleChildren;
  }

  /**
   * Called repeatedly in hot loops for tree traversal and row depth/connector lookups.
   * Overrides should keep reads cheap: cache expensive computations and clear those
   * caches in invalidateVisibleState().
   */
  get directVisibleChildren(): BaseNode[] {
    if (!this.expanded) {
      return [];
    }

    return this.children;
  }

  get maxIssueSeverity(): Level {
    if (this._max_severity) {
      return this._max_severity;
    }

    for (const error of this.errors) {
      if (error.level === 'error' || error.level === 'fatal') {
        this._max_severity = error.level;
        return this._max_severity;
      }
    }

    return 'unknown';
  }

  get path(): TraceTree.NodePath {
    return `${this.type}-${this.id}`;
  }

  get transactionId(): string | undefined {
    return this.value && 'transaction_id' in this.value
      ? this.value.transaction_id
      : undefined;
  }

  private _isValidMeasurements(
    measurements: Record<string, any>
  ): measurements is Record<string, Measurement> {
    return Object.values(measurements).every(
      m => m && 'value' in m && typeof m.value === 'number'
    );
  }

  get measurements(): Record<string, Measurement> | undefined {
    if (
      this.value &&
      'measurements' in this.value &&
      this.value.measurements &&
      this._isValidMeasurements(this.value.measurements)
    ) {
      return this.value.measurements;
    }

    return undefined;
  }

  get attributes(): Record<string, string | number | boolean> | undefined {
    return this.value && 'additional_attributes' in this.value
      ? this.value.additional_attributes
      : undefined;
  }

  get traceOrigin(): number {
    if (
      !Array.isArray(this.value) ||
      !this.value[0] ||
      !('additional_attributes' in this.value[0])
    ) {
      return 0;
    }

    const timeOrigin = getAttributeValue(
      this.value[0].additional_attributes ?? {},
      'browser.performance.time_origin',
      'number'
    );

    return Number(timeOrigin ?? 0) * 1000;
  }

  isRootNodeChild(): boolean {
    return this.parent?.value === null;
  }

  isLastChild(): boolean {
    if (!this.parent) {
      return false;
    }

    const visibleChildren = this.parent.directVisibleChildren;
    return visibleChildren[visibleChildren.length - 1] === this;
  }

  hasVisibleChildren(): boolean {
    return this.visibleChildren.length > 0;
  }

  hasDirectVisibleChildren(): boolean {
    return this.directVisibleChildren.length > 0;
  }

  get canCollapse(): boolean {
    return this.expanded;
  }

  matchById(id: string): boolean {
    const hasMatchingErrors = Array.from(this.errors).some(
      error => error.event_id === id
    );
    const hasMatchingOccurrences = Array.from(this.occurrences).some(
      occurrence => occurrence.event_id === id
    );

    return this.id === id || hasMatchingErrors || hasMatchingOccurrences;
  }

  /**
   * Discards visible-tree caches stored on this node only. Does not update tree.list
   * or invalidate other nodes whose visible state depends on this node.
   */
  invalidateVisibleState() {
    this.connectors = undefined;
    this.depth = undefined;
    this.visibleParent = undefined;
  }

  /**
   * Discards visible-tree caches on this node and all descendants, including nodes
   * hidden by collapsed transactions or autogroups. Does not update tree.list.
   * Choose a subtree that contains all affected parent and sibling relationships;
   * ancestors and siblings outside it are not invalidated.
   */
  invalidateSubtreeVisibleState() {
    this.invalidateVisibleState();
    this.forEachChild(child => child.invalidateVisibleState());
  }

  getNextTraversalNodes(): BaseNode[] {
    return this.children;
  }

  /**
   * Cycle Detection Strategy
   *
   * Traversals track visited nodes to prevent infinite loops when trace data
   * contains circular references (for example, a parent_span_id chain that
   * loops back to an ancestor). When a cycle is detected, the node is skipped
   * so the UI can render the remaining subtree safely.
   *
   * Traverses all children using depth-first search with cycle detection.
   * @param callback - Called for each node. Return `true` to stop traversal early.
   */
  private traverseChildren(callback: (node: BaseNode) => boolean | void): void {
    const queue: BaseNode[] = [...this.getNextTraversalNodes()];
    const visited = new Set<BaseNode>();
    visited.add(this);

    while (queue.length > 0) {
      const next = queue.pop()!;

      if (visited.has(next)) {
        continue;
      }
      visited.add(next);

      if (callback(next) === true) {
        return;
      }

      const children = next.getNextTraversalNodes();
      for (let i = children.length - 1; i >= 0; i--) {
        queue.push(children[i]!);
      }
    }
  }

  findChild<ChildType extends BaseNode = BaseNode>(
    predicate: (child: BaseNode) => child is ChildType
  ): ChildType | null;
  findChild(predicate: (child: BaseNode) => boolean): BaseNode | null;
  findChild<ChildType extends BaseNode = BaseNode>(
    predicate: (child: BaseNode) => child is ChildType
  ): ChildType | null {
    let result: ChildType | null = null;
    this.traverseChildren(node => {
      if (predicate(node)) {
        result = node;
        return true;
      }
      return;
    });
    return result;
  }

  findAllChildren<ChildType extends BaseNode = BaseNode>(
    predicate: (child: BaseNode) => child is ChildType
  ): ChildType[];
  findAllChildren(predicate: (child: BaseNode) => boolean): BaseNode[];
  findAllChildren<ChildType extends BaseNode = BaseNode>(
    predicate: (child: BaseNode) => child is ChildType
  ): ChildType[] {
    const results: ChildType[] = [];
    this.traverseChildren(node => {
      if (predicate(node)) {
        results.push(node);
      }
    });
    return results;
  }

  forEachChild(callback: (child: BaseNode) => void) {
    this.traverseChildren(callback);
  }

  findParent<ParentType extends BaseNode = BaseNode>(
    predicate: (parent: BaseNode) => parent is ParentType
  ): ParentType | null;
  findParent(predicate: (parent: BaseNode) => boolean): BaseNode | null;
  findParent<ParentType extends BaseNode = BaseNode>(
    predicate: (parent: BaseNode) => parent is ParentType
  ): ParentType | null {
    const visited = new Set<BaseNode>();
    visited.add(this);

    let current = this.parent;
    while (current) {
      // Cycle detection: stop if we've seen this node before
      if (visited.has(current)) {
        break;
      }
      visited.add(current);

      if (predicate(current)) {
        return current;
      }
      current = current.parent;
    }
    return null;
  }

  findParentEapTransaction(): EapSpanNode | null {
    return this.findParent(
      (p): p is EapSpanNode => isEAPSpanNode(p) && p.value.is_transaction
    );
  }

  /**
   * Sets the expanded state without updating `tree.list`, for bulk changes
   * followed by one `tree.rebuild()`. Returns whether the state changed.
   */
  setExpanded(expanding: boolean): boolean {
    if (expanding === this.expanded) {
      return false;
    }
    this.expanded = expanding;
    return true;
  }

  expand(expanding: boolean, tree: TraceTree): boolean {
    const index = tree.list.indexOf(this);

    if (expanding === this.expanded) {
      return false;
    }

    if (expanding) {
      // Flip expanded so that we can collect visible children
      this.expanded = expanding;

      // Flip expanded so that we can collect visible children
      tree.list.splice(index + 1, 0, ...this.visibleChildren);
    } else {
      tree.list.splice(index + 1, this.visibleChildren.length);

      this.expanded = expanding;
    }

    this.invalidateSubtreeVisibleState();
    return true;
  }

  makeBarTextColor(inside: boolean, theme: Theme): string {
    return inside ? 'white' : theme.tokens.content.secondary;
  }

  /**
   * Makes the color of the node's bar in the waterfall.
   */
  makeBarColor(theme: Theme): string {
    return pickBarColor('default', theme);
  }

  pathToNode(): TraceTree.NodePath[] {
    const path = this.path;

    if (!path) {
      return [];
    }

    return [path];
  }

  matchByPath(path: TraceTree.NodePath): boolean {
    if (!path.startsWith(`${this.type}-`)) {
      return false;
    }

    // Extract id after the first occurrence of `${this.type}-`
    const id = path.slice(this.type.length + 1);
    if (!id) {
      return false;
    }
    return this.id === id;
  }

  abstract get drawerTabsTitle(): string;

  abstract get traceHeaderTitle(): {title: string; subtitle?: string};

  abstract analyticsName(): string;

  /**
   * Prints the node in a human readable format for debugging purposes. Used in snapshot tests.
   */
  abstract printNode(): string;

  abstract renderWaterfallRow<NodeType extends TraceTree.Node = TraceTree.Node>(
    props: TraceRowProps<NodeType>
  ): React.ReactNode;

  abstract matchWithFreeText(key: string): boolean;

  abstract resolveValueFromSearchKey(key: string): any | null;
}
