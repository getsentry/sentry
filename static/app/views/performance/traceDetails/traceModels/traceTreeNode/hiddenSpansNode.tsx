import {t} from 'sentry/locale';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {TraceHiddenSpansRow} from 'sentry/views/performance/traceDetails/traceRow/traceHiddenSpansRow';
import type {TraceRowProps} from 'sentry/views/performance/traceDetails/traceRow/traceRow';

import {BaseNode} from './baseNode';
import type {EapSpanNode} from './eapSpanNode';

type HiddenSpansMeasurement = {count: number; space: [number, number]};

export class HiddenSpansNode extends BaseNode<TraceTree.HiddenSpans> {
  id: string;
  type: TraceTree.NodeType;

  private owner: EapSpanNode;
  private measurement: HiddenSpansMeasurement | null = null;

  constructor(owner: EapSpanNode) {
    super(owner, {type: 'hidden_spans'}, null);

    this.owner = owner;
    this.id = `${owner.id}-hidden`;
    this.type = 'hs';
    this.canShowDetails = false;
    this.expanded = false;
  }

  measure(): HiddenSpansMeasurement {
    if (!this.measurement) {
      let count = 0;
      let start = Number.POSITIVE_INFINITY;
      let end = Number.NEGATIVE_INFINITY;

      for (const span of this.owner.hiddenSpans()) {
        count++;
        start = Math.min(start, span.space[0]);
        end = Math.max(end, span.space[0] + span.space[1]);
      }

      this.space = count > 0 ? [start, end - start] : [0, 0];
      this.measurement = {count, space: this.space};
    }

    return this.measurement;
  }

  invalidate() {
    super.invalidate();
    this.measurement = null;
  }

  get drawerTabsTitle(): string {
    return t('Hidden spans');
  }

  get traceHeaderTitle(): {title: string; subtitle?: string} {
    return {title: t('Trace')};
  }

  analyticsName(): string {
    return 'hidden spans';
  }

  printNode(): string {
    return `hidden spans (${this.measure().count})`;
  }

  renderWaterfallRow<NodeType extends TraceTree.Node = TraceTree.Node>(
    props: TraceRowProps<NodeType>
  ): React.ReactNode {
    return <TraceHiddenSpansRow {...props} node={this} />;
  }

  expand(expanding: boolean, tree: TraceTree): boolean {
    return expanding && !!this.parent && this.parent.expand(true, tree);
  }

  matchById(_id: string): boolean {
    return false;
  }

  matchWithFreeText(_query: string): boolean {
    return false;
  }

  resolveValueFromSearchKey(_key: string): any | null {
    return null;
  }
}
