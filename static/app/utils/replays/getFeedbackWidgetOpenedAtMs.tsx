import type {RecordingFrame, serializedNodeWithId} from './types';
import {EventType, IncrementalSource} from './types';

function findBody(
  node: serializedNodeWithId,
  depth = 0
): serializedNodeWithId | undefined {
  if ('tagName' in node && node.tagName === 'body') {
    return node;
  }
  // `<body>` sits directly under the document or `<html>`.
  if (depth >= 2 || !('childNodes' in node)) {
    return undefined;
  }
  for (const child of node.childNodes) {
    const body = findBody(child, depth + 1);
    if (body) {
      return body;
    }
  }
  return undefined;
}

/**
 * Whether `<body>` can't scroll vertically. Only that axis counts, because pages
 * often hide horizontal overflow on `<body>` themselves.
 *
 * rrweb records a style attribute either as the whole string, or as a diff of
 * the longhand properties that changed.
 */
function isOverflowHidden(style: unknown, wasHidden: boolean | undefined) {
  if (typeof style === 'string') {
    // `overflow: hidden`, `overflow: <x> hidden` or `overflow-y: hidden`
    return /(?:^|;)\s*overflow(?:-y)?\s*:\s*(?:\S+\s+)?hidden\s*(?:!important\s*)?(?:;|$)/.test(
      style
    );
  }
  if (!style || typeof style !== 'object') {
    return false;
  }
  if (!('overflow-y' in style)) {
    return wasHidden;
  }
  const value = style['overflow-y'];
  return (Array.isArray(value) ? value[0] : value) === 'hidden';
}

/**
 * The SDK's feedback widget sets `overflow: hidden` on `<body>` when it opens
 * and restores it when it closes, after the feedback is sent. Returns the last
 * time `<body>` went from scrollable to hidden, as long as it is still hidden
 * when the feedback is submitted.
 *
 * Replay can take a new full snapshot as the widget opens, so the change shows
 * up either as a style change on `<body>`, or as a snapshot where `<body>` is
 * already hidden.
 */
export function getFeedbackWidgetOpenedAtMs({
  rrwebFrames,
  submittedAtMs,
}: {
  /**
   * Sorted by timestamp
   */
  rrwebFrames: RecordingFrame[];
  submittedAtMs: number;
}): number | undefined {
  let bodyId: number | undefined;
  let isHidden: boolean | undefined;
  let openedAtMs: number | undefined;

  for (const frame of rrwebFrames) {
    if (frame.timestamp > submittedAtMs) {
      break;
    }

    let nextIsHidden = isHidden;
    if (frame.type === EventType.FullSnapshot) {
      const body = findBody(frame.data.node);
      bodyId = body?.id;
      nextIsHidden =
        body && 'attributes' in body
          ? isOverflowHidden(body.attributes.style, undefined)
          : undefined;
    } else if (
      frame.type === EventType.IncrementalSnapshot &&
      frame.data.source === IncrementalSource.Mutation
    ) {
      for (const mutation of frame.data.attributes) {
        if (mutation.id === bodyId && 'style' in mutation.attributes) {
          nextIsHidden = isOverflowHidden(mutation.attributes.style, nextIsHidden);
        }
      }
    } else {
      continue;
    }

    if (isHidden === false && nextIsHidden === true) {
      openedAtMs = frame.timestamp;
    }
    isHidden = nextIsHidden;
  }

  return isHidden ? openedAtMs : undefined;
}
