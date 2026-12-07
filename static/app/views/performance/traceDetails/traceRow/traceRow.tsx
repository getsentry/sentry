import {Fragment} from 'react';
import type {Theme} from '@emotion/react';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import type {PlatformKey} from 'sentry/types/platform';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import type {BaseNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/baseNode';
import {
  getNodeDepth,
  getNodeConnectors,
  isLastVisibleChild,
} from 'sentry/views/performance/traceDetails/traceModels/traceTreeTraversal';
import type {VirtualizedViewManager} from 'sentry/views/performance/traceDetails/traceRenderers/virtualizedViewManager';

export const TRACE_COUNT_FORMATTER = Intl.NumberFormat(undefined, {notation: 'compact'});

export const TRACE_RIGHT_COLUMN_EVEN_CLASSNAME = 'TraceRightColumn';
export const TRACE_RIGHT_COLUMN_ODD_CLASSNAME = [
  TRACE_RIGHT_COLUMN_EVEN_CLASSNAME,
  'Odd',
].join(' ');
export const TRACE_CHILDREN_COUNT_WRAPPER_CLASSNAME = 'TraceChildrenCountWrapper';
export const TRACE_CHILDREN_COUNT_WRAPPER_ORPHANED_CLASSNAME = [
  TRACE_CHILDREN_COUNT_WRAPPER_CLASSNAME,
  'Orphaned',
].join(' ');

export interface TraceRowProps<T extends TraceTree.Node> {
  index: number;
  listColumnClassName: string;
  listColumnStyle: React.CSSProperties;
  manager: VirtualizedViewManager;
  node: T;
  onExpand: (e: React.MouseEvent) => void;
  onExpandDoubleClick: (e: React.MouseEvent) => void;
  onRowClick: (e: React.MouseEvent<HTMLElement>) => void;
  onRowDoubleClick: (e: React.MouseEvent) => void;
  onRowKeyDown: (e: React.KeyboardEvent) => void;
  onSpanArrowClick: (e: React.MouseEvent) => void;
  previouslyFocusedNodeRef: React.MutableRefObject<BaseNode | null>;
  projects: Record<string, PlatformKey | undefined>;
  registerListColumnRef: (e: HTMLDivElement | null) => void;
  registerSpanArrowRef: (e: HTMLButtonElement | null) => void;
  registerSpanColumnRef: (e: HTMLDivElement | null) => void;
  rowSearchClassName: string;
  spanColumnClassName: string;
  style: React.CSSProperties;
  tabIndex: number;
  theme: Theme;
  trace_id: string | undefined;
  virtualized_index: number;
  pinnedAttributeCell?: React.ReactNode;
}

export function maybeFocusTraceRow(
  ref: HTMLDivElement | null,
  node: BaseNode,
  previouslyFocusedNodeRef: React.MutableRefObject<BaseNode | null>
) {
  if (!ref) {
    return;
  }
  if (node === previouslyFocusedNodeRef.current) {
    return;
  }

  previouslyFocusedNodeRef.current = node;
  // The virtualized list already scrolls its own container to this row. Letting the browser
  // scroll too yanks the whole page to the trace wherever it is embedded, e.g. in Seer content.
  ref.focus({preventScroll: true});
}

export function TraceRowConnectors(props: {
  manager: VirtualizedViewManager;
  node: BaseNode;
}) {
  const hasChildren = props.node.hasDirectVisibleChildren();
  const nodeDepth = getNodeDepth(props.node);

  return (
    <Fragment>
      {getNodeConnectors(props.node).map((c, i) => {
        return (
          <span
            key={i}
            style={{
              left: -(
                Math.abs(Math.abs(c) - nodeDepth) * props.manager.row_depth_padding
              ),
            }}
            className={`TraceVerticalConnector ${c <= 0 ? 'Orphaned' : ''}`}
          />
        );
      })}
      {hasChildren ? <span className="TraceExpandedVerticalConnector" /> : null}
      {isLastVisibleChild(props.node) ? (
        <span className="TraceVerticalLastChildConnector" />
      ) : null}
    </Fragment>
  );
}

export function TraceChildrenButton(props: {
  children: React.ReactNode;
  icon: React.ReactNode;
  onClick: (e: React.MouseEvent) => void;
  onDoubleClick: (e: React.MouseEvent) => void;
  status?: 'idle' | 'loading';
}) {
  return (
    <button
      className="TraceChildrenCount"
      onClick={props.onClick}
      onDoubleClick={props.onDoubleClick}
    >
      <div className="TraceChildrenCountContent">{props.children}</div>
      <div className="TraceChildrenCountAction">
        {props.icon}
        {props.status === 'loading' ? (
          <LoadingIndicator className="TraceActionsLoadingIndicator" size={8} />
        ) : null}
      </div>
    </button>
  );
}
