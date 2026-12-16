import {t} from 'sentry/locale';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {TraceLinkedTraceRow} from 'sentry/views/performance/traceDetails/traceRow/traceLinkedTraceRow';
import type {TraceRowProps} from 'sentry/views/performance/traceDetails/traceRow/traceRow';

import {BaseNode, type TraceTreeNodeExtra} from './baseNode';
import type {EapSpanNode} from './eapSpanNode';

/**
 * Boundary between this trace and a trace that one of its spans links to. The browser starts
 * the document request, so the server trace that handled it is its own trace, linked from the
 * pageload's `browser.request` span. This node shows that trace in place, on the same timeline.
 */
export class LinkedTraceNode extends BaseNode<TraceTree.LinkedTracePlaceholder> {
  id: string;
  type: TraceTree.NodeType;

  /** The span that has the link, e.g. `browser.request`. */
  readonly linkSource: EapSpanNode;

  constructor(
    linkSource: EapSpanNode,
    value: TraceTree.LinkedTracePlaceholder,
    extra: TraceTreeNodeExtra | null
  ) {
    super(linkSource, value, extra);

    this.linkSource = linkSource;
    this.id = `${linkSource.id}-linked-${value.trace_id}`;
    // No hyphen: node paths are `${type}-${id}`, and readers split at the first hyphen.
    this.type = 'lt';
    this.canAutogroup = false;
    this.allowNoInstrumentationNodes = false;
  }

  get description(): string {
    return this.value.root_name ?? t('Server trace');
  }

  get drawerTabsTitle(): string {
    return t('Server trace');
  }

  get traceHeaderTitle(): {title: string; subtitle?: string} {
    return {title: t('Server trace'), subtitle: this.value.trace_id};
  }

  analyticsName(): string {
    return 'linked trace';
  }

  printNode(): string {
    return `linked trace - ${this.value.link_type} - ${this.value.trace_id}`;
  }

  renderWaterfallRow<NodeType extends TraceTree.Node = TraceTree.Node>(
    props: TraceRowProps<NodeType>
  ): React.ReactNode {
    return <TraceLinkedTraceRow {...props} node={this} />;
  }

  matchWithFreeText(query: string): boolean {
    return this.value.trace_id.includes(query) || 'server trace'.includes(query);
  }

  resolveValueFromSearchKey(_key: string): any | null {
    return null;
  }
}
