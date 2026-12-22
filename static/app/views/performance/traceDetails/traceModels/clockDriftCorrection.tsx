import type {Organization} from 'sentry/types/organization';
import {formatTraceDuration} from 'sentry/utils/duration/formatTraceDuration';
import {isEAPSpanNode} from 'sentry/views/performance/traceDetails/traceGuards';

import type {BaseNode} from './traceTreeNode/baseNode';
import type {EapSpanNode} from './traceTreeNode/eapSpanNode';
import {traceChronologicalSort} from './traceTreeNode/utils';

/**
 * Clock drift smaller than this is not corrected. A few milliseconds of overlap are invisible at
 * normal zoom levels, and are within what browsers' coarsened timers can produce on their own, so
 * correcting and flagging them would mostly add noise.
 */
export const MIN_CLOCK_DRIFT_CORRECTION_MS = 10;

/**
 * The clock drift icon is part of the span's duration label. The label placement makes room for it,
 * so keep these in sync with the icon's styles.
 */
export const CLOCK_DRIFT_ICON_SIZE_PX = 12; // the `xs` icon size
export const CLOCK_DRIFT_ICON_GAP_PX = 4;

export function hasClockDriftCorrectionFeature(
  organization: Organization | null
): boolean {
  return (
    organization?.features.includes('trace-waterfall-clock-drift-correction') ?? false
  );
}

/**
 * Formats a signed offset, e.g. `+312.00ms` or `−1.42s`.
 */
export function formatClockDriftOffset(offsetMs: number): string {
  const sign = offsetMs < 0 ? '−' : '+';
  return `${sign}${formatTraceDuration(Math.abs(offsetMs))}`;
}

type ClientServerPair = {client: EapSpanNode; server: EapSpanNode};

/**
 * A server span continuing a trace from a client span in another process. Their timestamps come
 * from different clocks, so they can disagree.
 */
function isClientServerPair(client: EapSpanNode, server: EapSpanNode): boolean {
  if (!client.op?.startsWith('http.client') || !server.op?.startsWith('http.server')) {
    return false;
  }

  // The server span starting a new segment is what tells us the request left the client's
  // process. We can't rely on the project or SDK: full-stack frameworks like Next.js report both
  // sides under the same project and SDK name.
  return server.value.is_transaction;
}

function getSegment(node: EapSpanNode): BaseNode {
  if (node.value.is_transaction) {
    return node;
  }
  // Without a segment, the span is its own group.
  return node.findParentEapTransaction() ?? node;
}

function findClientServerPairs(root: BaseNode): ClientServerPair[] {
  const pairs: ClientServerPair[] = [];

  root.forEachChild(node => {
    if (!isEAPSpanNode(node)) {
      return;
    }
    for (const child of node.children) {
      if (isEAPSpanNode(child) && isClientServerPair(node, child)) {
        pairs.push({client: node, server: child});
      }
    }
  });

  return pairs;
}

/**
 * Returns the range of shifts (in ms) that would place the server span inside the client span,
 * or null if the server span is longer than the client span. A longer server span cannot be
 * explained by clock drift (e.g. streaming responses or work after an aborted request), so we
 * leave it alone.
 */
export function getAlignmentRange(
  clientSpace: [number, number],
  serverSpace: [number, number]
): [min: number, max: number] | null {
  const [clientStart, clientDuration] = clientSpace;
  const [serverStart, serverDuration] = serverSpace;

  const min = clientStart - serverStart;
  const max = clientStart + clientDuration - (serverStart + serverDuration);

  return min <= max ? [min, max] : null;
}

/**
 * Picks the smallest shift within the range. We don't center the server span, because the
 * request leg (incl. connection setup and CORS preflights) is usually much longer than the
 * response leg, so centering would distort more than it fixes.
 */
export function getSmallestShift([min, max]: [number, number]): number {
  if (min > 0) {
    return min;
  }
  if (max < 0) {
    return max;
  }
  return 0;
}

function isWithinRange(
  range: [number, number],
  shift: number,
  tolerance: number
): boolean {
  return range[0] - tolerance <= shift && shift <= range[1] + tolerance;
}

/**
 * Returns the shift that a strict majority of the ranges contain, give or take the tolerance, or
 * null if there is no such shift.
 */
function findConsensus(
  ranges: Array<[number, number]>,
  tolerance: number
): number | null {
  // Each range votes for every shift it contains. Visit the endpoints in sorted order
  // to count the votes without rescanning all ranges for every candidate.
  const candidates = new Map<number, {count: number; ends: number; starts: number}>();
  function boundary(shift: number) {
    let entry = candidates.get(shift);
    if (!entry) {
      entry = {starts: 0, ends: 0, count: 0};
      candidates.set(shift, entry);
    }
    return entry;
  }

  boundary(0);
  for (const [min, max] of ranges) {
    boundary(min - tolerance).starts++;
    boundary(max + tolerance).ends++;
  }

  let active = 0;
  for (const [, entry] of Array.from(candidates).sort(([a], [b]) => a - b)) {
    // Both endpoints are inclusive, including when two ranges just touch.
    active += entry.starts;
    entry.count = active;
    active -= entry.ends;
  }

  // Use input order to break ties between equally close shifts on opposite sides of zero.
  let consensus = 0;
  let consensusCount = 0;
  for (const [candidate, {count}] of candidates) {
    if (
      count > consensusCount ||
      (count === consensusCount && Math.abs(candidate) < Math.abs(consensus))
    ) {
      consensus = candidate;
      consensusCount = count;
    }
  }

  return consensusCount * 2 > ranges.length ? consensus : null;
}

/**
 * All requests made from the same process share one clock, so clock drift moves all of them by the
 * same amount. We look for the shift that most requests agree on, and only correct the requests
 * that agree with it. A request that disagrees is misaligned for another reason (e.g. a retry or a
 * reused trace header), which shifting would only hide.
 *
 * Requests whose ranges miss each other by up to {@link MIN_CLOCK_DRIFT_CORRECTION_MS} can still
 * agree on a shift: their timestamps come from timers with limited precision, so exact agreement can
 * be too strict. We only fall back to this tolerance if no strict majority agrees exactly, otherwise
 * a request just outside the tolerance would pull the requests that already fit along with it.
 *
 * If there is no strict majority, the requests contradict each other and we can't tell which ones
 * are off, so we correct none of them.
 */
export function getClockDriftShifts(
  ranges: Array<[number, number] | null>
): Array<number | null> {
  const validRanges = ranges.filter((range): range is [number, number] => range !== null);
  if (validRanges.length === 0) {
    return ranges.map(() => null);
  }

  const exactConsensus = findConsensus(validRanges, 0);
  const tolerance = exactConsensus === null ? MIN_CLOCK_DRIFT_CORRECTION_MS : 0;
  const consensus = exactConsensus ?? findConsensus(validRanges, tolerance);
  if (consensus === null) {
    return ranges.map(() => null);
  }

  const agrees = (range: [number, number] | null): range is [number, number] =>
    range !== null && isWithinRange(range, consensus, tolerance);

  // Use the smallest shift that fits all agreeing requests exactly. If they only agree within the
  // tolerance, split the difference so no request is off by more than the others. Unless one of
  // them already fits: moving it out of its client span for another request's near miss would only
  // trade one misaligned request for two.
  let min = Number.NEGATIVE_INFINITY;
  let max = Number.POSITIVE_INFINITY;
  let anyAlreadyFits = false;
  for (const range of ranges) {
    if (agrees(range)) {
      min = Math.max(min, range[0]);
      max = Math.min(max, range[1]);
      anyAlreadyFits ||= range[0] <= 0 && range[1] >= 0;
    }
  }
  let shift = 0;
  if (min <= max) {
    shift = getSmallestShift([min, max]);
  } else if (!anyAlreadyFits) {
    shift = (min + max) / 2;
  }

  return ranges.map(range => (agrees(range) ? shift : null));
}

function shiftSubtree(server: BaseNode, offsetMs: number): void {
  const shift = (node: BaseNode) => {
    node.space = [node.space[0] + offsetMs, node.space[1]];
    node.clockDriftOffsetMs += offsetMs;
  };

  shift(server);
  server.forEachChild(shift);
}

/**
 * Net shifts below what formatted durations can show. These are left over when a shift cancels
 * the one before it, plus floating point error.
 */
const CANCELLED_SHIFT_MS = 0.005;

/**
 * Finds the server spans whose clock disagrees with the client spans that made the requests, and
 * the shift that corrects each of them along with its subtree. Does not move any nodes.
 *
 * Shifts are relative to the client span. Moving a client span moves the server spans below it by
 * the same amount, so the shifts do not depend on each other.
 */
function findClockDriftShifts(root: BaseNode): Map<BaseNode, number> {
  // Requests are grouped by the segment they were made from. A segment always runs in a single
  // process, so all its requests share one clock. A project or SDK does not: NextJS projects run
  // on clients and server for example, each with its own clock.
  const groups = new Map<BaseNode, ClientServerPair[]>();

  for (const pair of findClientServerPairs(root)) {
    const key = getSegment(pair.client);
    const group = groups.get(key);
    if (group) {
      group.push(pair);
    } else {
      groups.set(key, [pair]);
    }
  }

  const shiftsByServer = new Map<BaseNode, number>();

  for (const pairs of groups.values()) {
    const ranges = pairs.map(({client, server}) =>
      getAlignmentRange(client.space, server.space)
    );
    const shifts = getClockDriftShifts(ranges);

    for (const [index, {server}] of pairs.entries()) {
      const shift = shifts[index] ?? 0;
      if (Math.abs(shift) >= MIN_CLOCK_DRIFT_CORRECTION_MS) {
        shiftsByServer.set(server, shift);
      }
    }
  }

  return shiftsByServer;
}

/**
 * Whether {@link applyClockDriftCorrection} would move any spans. Does not move them, so it can be
 * used while the correction is disabled.
 */
export function needsClockDriftCorrection(root: BaseNode): boolean {
  // Shifts can cancel each other further down the tree, but never the one furthest up, so any
  // shift means that a span would be moved
  return findClockDriftShifts(root).size > 0;
}

/**
 * Moves server subtrees into the client spans that made the requests, if the clocks of both
 * sides disagree. Only node spaces change, the original timestamps stay intact.
 *
 * Must run before autogrouping and missing instrumentation detection, as these derive their
 * spaces from the spans.
 *
 * Returns the number of server subtrees that were moved.
 */
export function applyClockDriftCorrection(root: BaseNode): number {
  const shifts = findClockDriftShifts(root);
  for (const [server, shift] of shifts) {
    shiftSubtree(server, shift);
  }

  // A service can be shifted back by the amount its caller was shifted, e.g. a service with a
  // synced clock called by a service with a drifting clock. It ends up where it was recorded, so
  // it should not be shown or counted as shifted.
  let correctedCount = 0;
  for (const server of shifts.keys()) {
    if (Math.abs(server.clockDriftOffsetMs) < CANCELLED_SHIFT_MS) {
      shiftSubtree(server, -server.clockDriftOffsetMs);
    } else {
      server.isClockDriftCorrectionRoot = true;
      correctedCount++;
    }
    // A shifted server can now start before or after other children of its client span
    server.parent?.children.sort(traceChronologicalSort);
  }

  return correctedCount;
}

/**
 * The space a node was recorded at, before clock drift correction moved it. Data stored with the
 * node, like its profiles and issues, has to be queried by this space, not the one shown.
 */
export function getRecordedSpace(node: BaseNode): [start: number, duration: number] {
  return [node.space[0] - node.clockDriftOffsetMs, node.space[1]];
}

/**
 * The range the node and its descendants were recorded in. Clock drift correction can move
 * descendants away from the node, so the node's own recorded space may not cover them, e.g. for
 * the trace node.
 */
export function getRecordedSubtreeSpace(
  node: BaseNode
): [start: number, duration: number] {
  const [recordedStart, recordedDuration] = getRecordedSpace(node);
  let start = recordedStart;
  let end = recordedStart + recordedDuration;

  node.forEachChild(child => {
    if (child.clockDriftOffsetMs === 0) {
      return;
    }
    const [childStart, childDuration] = getRecordedSpace(child);
    start = Math.min(start, childStart);
    end = Math.max(end, childStart + childDuration);
  });

  return [start, end - start];
}

/**
 * Restores the original spaces of all nodes moved by {@link applyClockDriftCorrection}.
 */
export function removeClockDriftCorrection(root: BaseNode): void {
  const parentsOfMovedNodes = new Set<BaseNode>();
  const restore = (node: BaseNode) => {
    if (node.isClockDriftCorrectionRoot && node.parent) {
      parentsOfMovedNodes.add(node.parent);
    }
    node.isClockDriftCorrectionRoot = false;
    if (node.clockDriftOffsetMs !== 0) {
      node.space = getRecordedSpace(node);
      node.clockDriftOffsetMs = 0;
    }
  };

  restore(root);
  root.forEachChild(restore);

  for (const parent of parentsOfMovedNodes) {
    parent.children.sort(traceChronologicalSort);
  }
}
