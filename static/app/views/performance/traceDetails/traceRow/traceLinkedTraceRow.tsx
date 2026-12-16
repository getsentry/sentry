import {Fragment, useCallback} from 'react';
import {useTheme} from '@emotion/react';
import {IconLink} from '@sentry/icons/link';
import {IconOpen} from '@sentry/icons/open';

import {t, tn} from 'sentry/locale';
import {formatTraceDuration} from 'sentry/utils/duration/formatTraceDuration';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {TraceIcons} from 'sentry/views/performance/traceDetails/traceIcons';
import type {LinkedTraceNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/linkedTraceNode';
import {getTraceDetailsUrl} from 'sentry/views/performance/traceDetails/traceUrl';

import {
  maybeFocusTraceRow,
  TRACE_COUNT_FORMATTER,
  TraceChildrenButton,
  TraceRowConnectors,
  type TraceRowProps,
} from './traceRow';

const STATUS_TEXT: Record<LinkedTraceNode['value']['status'], string> = {
  loaded: '',
  not_sampled: t('server trace was not sampled'),
  not_found: t('server trace not found'),
  error: t('server trace failed to load'),
};

/**
 * Boundary row of a linked server trace. The spans below it belong to another trace, so the row
 * says which one, draws its connector dashed, and its bar as an outline over the server's time.
 */
export function TraceLinkedTraceRow(props: TraceRowProps<LinkedTraceNode>) {
  const {node} = props;
  const {value} = node;
  const theme = useTheme();
  const organization = useOrganization();
  const location = useLocation();
  const navigate = useNavigate();

  const onOpenTrace = useCallback(
    (e: React.MouseEvent) => {
      e.stopPropagation();
      navigate(
        getTraceDetailsUrl({
          organization,
          traceSlug: value.trace_id,
          dateSelection: {},
          timestamp: value.start_timestamp,
          location,
        })
      );
    },
    [navigate, organization, location, value.trace_id, value.start_timestamp]
  );

  const shortTraceId = value.trace_id.slice(0, 8);
  const loaded = value.status === 'loaded';

  return (
    <div
      key={props.index}
      ref={r =>
        props.tabIndex === 0
          ? maybeFocusTraceRow(r, props.node, props.previouslyFocusedNodeRef)
          : undefined
      }
      tabIndex={props.tabIndex}
      className={`TraceRow LinkedTraceBoundary ${props.rowSearchClassName}`}
      onPointerDown={props.onRowClick}
      onKeyDown={props.onRowKeyDown}
      style={props.style}
    >
      <div
        className="TraceLeftColumn"
        ref={props.registerListColumnRef}
        onDoubleClick={props.onRowDoubleClick}
      >
        <div className="TraceLeftColumnInner" style={props.listColumnStyle}>
          <div className="TraceChildrenCountWrapper Orphaned">
            <TraceRowConnectors node={props.node} manager={props.manager} />
            {node.children.length > 0 ? (
              <TraceChildrenButton
                icon={<TraceIcons.Chevron direction={node.expanded ? 'down' : 'right'} />}
                onDoubleClick={props.onExpandDoubleClick}
                onClick={props.onExpand}
              >
                {TRACE_COUNT_FORMATTER.format(node.children.length)}
              </TraceChildrenButton>
            ) : null}
          </div>
          <span className="LinkedTraceBadge">
            <IconLink size="xs" />
            {t('Server trace')}
          </span>
          {loaded ? (
            <Fragment>
              <span className="TraceDescription" title={value.root_name}>
                {value.root_name ?? t('server spans')}
              </span>
              <span className="LinkedTraceMeta">
                {tn('%s span', '%s spans', value.span_count ?? 0)} · {shortTraceId}
              </span>
            </Fragment>
          ) : (
            <span className="LinkedTraceMeta">
              {STATUS_TEXT[value.status]} · {shortTraceId}
            </span>
          )}
          <button
            className="LinkedTraceOpen"
            onPointerDown={e => e.stopPropagation()}
            onClick={onOpenTrace}
            title={t('Open server trace %s', value.trace_id)}
            aria-label={t('Open server trace')}
          >
            <IconOpen size="xs" />
          </button>
        </div>
      </div>
      {props.pinnedAttributeCell}
      <div
        ref={props.registerSpanColumnRef}
        className={props.spanColumnClassName}
        onDoubleClick={props.onRowDoubleClick}
      >
        {loaded ? (
          <LinkedTraceBar
            {...props}
            color={theme.tokens.background.transparent.accent.muted}
          />
        ) : null}
      </div>
    </div>
  );
}

function LinkedTraceBar(props: TraceRowProps<LinkedTraceNode> & {color: string}) {
  const {manager, node, virtualized_index, color} = props;
  const duration = formatTraceDuration(node.space[1]);

  const registerSpanBarRef = useCallback(
    (ref: HTMLDivElement | null) => {
      manager.registerSpanBarRef(ref, node.space, color, virtualized_index);
    },
    [manager, node.space, color, virtualized_index]
  );

  const registerSpanBarTextRef = useCallback(
    (ref: HTMLDivElement | null) => {
      manager.registerSpanBarTextRef(ref, duration, node.space, virtualized_index);
    },
    [manager, duration, node.space, virtualized_index]
  );

  return (
    <Fragment>
      <div ref={registerSpanBarRef} className="TraceBar LinkedTraceBar" />
      <div ref={registerSpanBarTextRef} className="TraceBarDuration">
        <span className="TraceBarDurationText">{duration}</span>
      </div>
    </Fragment>
  );
}
