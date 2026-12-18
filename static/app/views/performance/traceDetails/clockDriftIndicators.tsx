import {Fragment, useLayoutEffect, useRef} from 'react';
import styled from '@emotion/styled';
import {IconClock} from '@sentry/icons/clock';

import {Tag} from '@sentry/scraps/badge';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import {formatTraceDuration} from 'sentry/utils/duration/formatTraceDuration';

import {formatClockDriftOffset} from './traceModels/clockDriftCorrection';
import type {VirtualizedViewManager} from './traceRenderers/virtualizedViewManager';

// These components take the correction values as props rather than the node: nodes are mutated in
// place when the correction is toggled, so the React Compiler would not see a change in the node.

/**
 * Explains the shift of a span in the waterfall. Wraps the elements that show the shift: the
 * duration label, and the ghost of the selected span. Renders the element as is if the span was not
 * shifted.
 *
 * The element must be a DOM element, so the tooltip can attach to it without a wrapper that would
 * break its positioning.
 */
export function ClockDriftTooltip({
  children,
  offsetMs,
}: {
  children: React.ReactElement;
  offsetMs: number;
}) {
  if (offsetMs === 0) {
    return children;
  }

  return (
    <Tooltip
      title={t(
        'Shifted by %s to correct for clock drift',
        formatClockDriftOffset(offsetMs)
      )}
      // Wrapping the short sentence leaves wide empty sides in the default 225px tooltip
      maxWidth="none"
      skipWrapper
    >
      {children}
    </Tooltip>
  );
}

/**
 * Marks the duration label of the root of a subtree moved to correct for clock drift.
 */
export function ClockDriftLabelIcon({visible}: {visible: boolean}) {
  if (!visible) {
    return null;
  }

  return (
    <span className="TraceClockDriftIcon" data-test-id="trace-clock-drift-icon">
      <IconClock size="xs" />
    </span>
  );
}

/**
 * Shown next to the duration in the drawer of a shifted span, as the drawer shows the recorded
 * timestamps while the waterfall shows the shifted ones.
 */
export function ClockDriftTag({offsetMs}: {offsetMs: number}) {
  if (offsetMs === 0) {
    return null;
  }

  const distance = formatTraceDuration(Math.abs(offsetMs));
  const title =
    offsetMs > 0
      ? t(
          "Shown %s later in the waterfall to correct for clock drift: the clocks of the services in this trace were out of sync. The span's duration and the timestamps below are unchanged.",
          distance
        )
      : t(
          "Shown %s earlier in the waterfall to correct for clock drift: the clocks of the services in this trace were out of sync. The span's duration and the timestamps below are unchanged.",
          distance
        );

  return (
    <Tooltip title={title} skipWrapper>
      <ClockDriftPill variant="muted" icon={<IconClock />}>
        {t('Shifted %s', formatClockDriftOffset(offsetMs))}
      </ClockDriftPill>
    </Tooltip>
  );
}

// Matches the shape of the duration comparison pill next to it
const ClockDriftPill = styled(Tag)`
  height: 21px;
  border-radius: ${p => p.theme.radius.xl};
  padding: 0 ${p => p.theme.space.md};
  font-size: ${p => p.theme.font.size.xs};
`;

/**
 * Shows where the selected span was recorded, before it was shifted to correct for clock drift. The
 * view manager positions the elements, like it does for span bars.
 *
 * Shown for every shifted span, not only the root of a moved subtree, so selecting a child shows
 * where it was recorded too. Only the selected span gets one, as all spans of a moved subtree are
 * shifted by the same offset, and a ghost on each would repeat the same arrow.
 */
export function ClockDriftGhost({
  manager,
  offsetMs,
  selected,
  space,
  virtualizedIndex,
}: {
  manager: VirtualizedViewManager;
  offsetMs: number;
  selected: boolean;
  space: [number, number];
  virtualizedIndex: number;
}) {
  const ghostRef = useRef<HTMLDivElement>(null);
  const connectorRef = useRef<HTMLDivElement>(null);
  const hintRef = useRef<HTMLDivElement>(null);
  const visible = selected && offsetMs !== 0;

  useLayoutEffect(() => {
    if (!visible || !ghostRef.current || !connectorRef.current || !hintRef.current) {
      return;
    }
    const ghost = {
      ghostRef: ghostRef.current,
      connectorRef: connectorRef.current,
      hintRef: hintRef.current,
      index: virtualizedIndex,
      offsetMs,
      space,
    };
    manager.registerClockDriftGhost(ghost);
    return () => manager.unregisterClockDriftGhost(ghost);
  }, [visible, manager, offsetMs, space, virtualizedIndex]);

  if (!visible) {
    return null;
  }

  return (
    <Fragment>
      <ClockDriftTooltip offsetMs={offsetMs}>
        <div
          ref={ghostRef}
          className="TraceClockDriftGhost"
          data-test-id="trace-clock-drift-ghost"
        />
      </ClockDriftTooltip>
      <div ref={connectorRef} className="TraceClockDriftConnector" />
      <Tooltip
        title={
          offsetMs > 0
            ? t('Originally recorded before the corrected trace starts')
            : t('Originally recorded after the corrected trace ends')
        }
        skipWrapper
      >
        <div
          ref={hintRef}
          className="TraceClockDriftConnectorHint"
          data-test-id="trace-clock-drift-connector-hint"
        />
      </Tooltip>
    </Fragment>
  );
}
