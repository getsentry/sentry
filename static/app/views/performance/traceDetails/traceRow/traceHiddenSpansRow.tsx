import {useCallback} from 'react';

import {tn} from 'sentry/locale';
import type {HiddenSpansNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/hiddenSpansNode';

import {maybeFocusTraceRow, TraceRowConnectors, type TraceRowProps} from './traceRow';

export function TraceHiddenSpansRow(props: TraceRowProps<HiddenSpansNode>) {
  const {manager, node, virtualized_index} = props;
  const {count} = node.measure();

  const registerSpanBarRef = useCallback(
    (ref: HTMLDivElement | null) => {
      manager.registerSpanBarRef(ref, node.space, 'transparent', virtualized_index);
    },
    [manager, node.space, virtualized_index]
  );

  return (
    <div
      key={props.index}
      ref={r =>
        props.tabIndex === 0
          ? maybeFocusTraceRow(r, props.node, props.previouslyFocusedNodeRef)
          : undefined
      }
      tabIndex={props.tabIndex}
      className={`HiddenSpans TraceRow ${props.rowSearchClassName}`}
      onPointerDown={props.onRowClick}
      onClick={props.onExpand}
      onKeyDown={props.onRowKeyDown}
      style={props.style}
    >
      <div className="TraceLeftColumn" ref={props.registerListColumnRef}>
        <div className="TraceLeftColumnInner" style={props.listColumnStyle}>
          <div className="TraceChildrenCountWrapper">
            <TraceRowConnectors node={props.node} manager={props.manager} />
          </div>
          <span className="TraceDescription">
            {tn('%s hidden span', '%s hidden spans', count)}
          </span>
        </div>
      </div>
      {props.pinnedAttributeCell}
      <div ref={props.registerSpanColumnRef} className={props.spanColumnClassName}>
        <div ref={registerSpanBarRef} className="TraceBar">
          <div className="TraceHiddenSpansBar" />
        </div>
      </div>
    </div>
  );
}
