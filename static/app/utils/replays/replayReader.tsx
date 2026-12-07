import * as Sentry from '@sentry/react';
import type {eventWithTime} from '@sentry/rrweb';
import memoize from 'lodash/memoize';
import {duration, type Duration} from 'moment-timezone';

import {defined} from 'sentry/utils/defined';
import type {FeedbackEvent} from 'sentry/utils/feedback/types';
import {localStorageWrapper} from 'sentry/utils/localStorage';
import {clamp} from 'sentry/utils/number/clamp';
import type {HydratedReplayRecord} from 'sentry/views/explore/replays/types';

import type {Extraction} from './extractDomNodes';
import {extractDomNodes} from './extractDomNodes';
import {getFeedbackWidgetOpenedAtMs} from './getFeedbackWidgetOpenedAtMs';
import {hydrateBreadcrumbs, replayInitBreadcrumb} from './hydrateBreadcrumbs';
import {hydrateErrors} from './hydrateErrors';
import {hydrateFrames} from './hydrateFrames';
import {clipEndFrame, recordingEndFrame} from './hydrateRRWebRecordingFrames';
import {hydrateSpans} from './hydrateSpans';
import {replayTimestamps} from './replayDataUtils';
import {replayerDomQuery} from './replayerDomQuery';
import type {
  BreadcrumbFrame,
  ClipWindow,
  ErrorFrame,
  fullSnapshotEvent,
  incrementalSnapshotEvent,
  OptionFrame,
  RawReplayError,
  RecordingFrame,
  ReplayFrame,
  serializedNodeWithId,
  SpanFrame,
  VideoEvent,
  WebVitalFrame,
} from './types';
import {
  BreadcrumbCategories,
  EventType,
  IncrementalSource,
  isCLSFrame,
  isConsoleFrame,
  isDeadClick,
  isDeadRageClick,
  isFeedbackFrame,
  isMetaFrame,
  isMemoryFrame,
  isSlowClickFrame,
  isTouchEndFrame,
  isTouchMoveFrame,
  isTouchStartFrame,
  isWebVitalFrame,
  NodeType,
} from './types';

interface ReplayReaderParams {
  /**
   * Loaded segment data
   *
   * This is a mix of rrweb data, breadcrumbs and spans/transactions sorted by time
   * All three types are mixed together.
   */
  attachments: unknown[] | undefined;

  /**
   * Error objects related to this replay
   *
   * Error instances could be frontend, backend, or come from the error platform
   * like performance-errors or replay-errors
   */
  errors: RawReplayError[] | undefined;

  /**
   * Is replay data still fetching?
   */
  fetching: boolean;

  /**
   * The root Replay event, created at the start of the browser session.
   */
  replayRecord: HydratedReplayRecord | undefined;

  /**
   * If provided, the replay will be clipped to this window.
   */
  clipWindow?: ClipWindow;

  /**
   * Relates to the setting of the clip window. If the event timestamp is before the replay started,
   * the clip window will be set to the start of the replay.
   */
  eventTimestampMs?: number;
  /**
   * Feedbacks in this replay
   */
  feedbackEvents?: FeedbackEvent[];
}

type RequiredNotNull<T> = {
  [P in keyof T]: NonNullable<T[P]>;
};

const sortFrames = (a: any, b: any) => a.timestampMs - b.timestampMs;

function removeDuplicateClicks(frames: BreadcrumbFrame[]) {
  const slowClickFrames = frames.filter(
    frame => frame.category === 'ui.slowClickDetected'
  );

  const clickFrames = frames.filter(frame => frame.category === 'ui.click');

  const otherFrames = frames.filter(
    frame => !(slowClickFrames.includes(frame) || clickFrames.includes(frame))
  );

  const uniqueClickFrames: BreadcrumbFrame[] = clickFrames.filter(clickFrame => {
    return !slowClickFrames.some(
      slowClickFrame =>
        slowClickFrame.data &&
        'nodeId' in slowClickFrame.data &&
        clickFrame.data &&
        'nodeId' in clickFrame.data &&
        slowClickFrame.data.nodeId === clickFrame.data.nodeId &&
        slowClickFrame.timestampMs === clickFrame.timestampMs
    );
  });

  return uniqueClickFrames.concat(otherFrames).concat(slowClickFrames);
}

// If a `navigation` crumb and `navigation.*` span happen within this timeframe,
// we'll consider them duplicates.
const DUPLICATE_NAV_THRESHOLD_MS = 2;

/**
 * How much of the replay to show when the event happened before it started.
 */
const EVENT_BEFORE_REPLAY_CLIP_MS = 10 * 1000;

const UNUSABLE_CLIP_WINDOW_MESSAGES = {
  invalid_timestamps:
    'replay.clip_window.invalid_timestamps: Clip window is not a real time range, playing the whole replay instead',
  outside_replay:
    'replay.clip_window.outside_replay: Clip window does not overlap the replay, playing the whole replay instead',
} as const;

/**
 * Report a clip window that could not be applied, so a caller passing a
 * timestamp that has nothing to do with the replay is visible rather than
 * silently widened to the whole recording.
 */
function reportUnusableClipWindow(
  reason: keyof typeof UNUSABLE_CLIP_WINDOW_MESSAGES,
  {
    clipWindow,
    eventTimestampMs,
    replayEnd,
    replayId,
    replayStart,
  }: {
    clipWindow: ClipWindow;
    replayEnd: number;
    replayId: string;
    replayStart: number;
    eventTimestampMs?: number;
  }
) {
  Sentry.logger.error(UNUSABLE_CLIP_WINDOW_MESSAGES[reason], {
    replay_id: replayId,
    event_timestamp_ms: eventTimestampMs,
    requested_start_timestamp_ms: clipWindow.startTimestampMs,
    requested_end_timestamp_ms: clipWindow.endTimestampMs,
    replay_start_timestamp_ms: replayStart,
    replay_end_timestamp_ms: replayEnd,
    // How far outside the recording the window fell, to separate a window that
    // just missed from one pointing at an unrelated time.
    ms_after_replay_end: clipWindow.startTimestampMs - replayEnd,
    ms_before_replay_start: replayStart - clipWindow.endTimestampMs,
    url: window.location.href,
  });
}

/**
 * Return a list of BreadcrumbFrames, where any navigation crumb is removed if
 * there is a matching navigation.* span to replace it.
 *
 * SpanFrame is preferred because they render with more specific titles.
 */
function removeDuplicateNavCrumbs(
  crumbFrames: BreadcrumbFrame[],
  spanFrames: SpanFrame[]
) {
  const navCrumbs = crumbFrames.filter(crumb => crumb.category === 'navigation');
  const otherBreadcrumbFrames = crumbFrames.filter(
    crumb => crumb.category !== 'navigation'
  );

  const navSpans = spanFrames.filter(span => span.op.startsWith('navigation.'));

  const uniqueNavCrumbs = navCrumbs.filter(
    crumb =>
      !navSpans.some(
        span => Math.abs(crumb.offsetMs - span.offsetMs) <= DUPLICATE_NAV_THRESHOLD_MS
      )
  );
  return otherBreadcrumbFrames.concat(uniqueNavCrumbs);
}

const MISSING_META_ERROR = 'Missing Meta Frame';
const MISSING_FULL_SNAPSHOT_ERROR = 'Missing Full Snapshot Frame';
const STRINGIFIED_ARRAYS_ERROR = 'Recording Arrays Serialized As Strings';

export class ReplayReader {
  static factory({
    attachments,
    errors,
    feedbackEvents,
    replayRecord,
    clipWindow,
    fetching,
    eventTimestampMs,
  }: ReplayReaderParams) {
    if (!attachments || !replayRecord || !errors) {
      return null;
    }

    try {
      return new ReplayReader({
        attachments,
        errors,
        feedbackEvents,
        replayRecord,
        fetching,
        clipWindow,
        eventTimestampMs,
      });
    } catch (err) {
      Sentry.captureException(err);

      // If something happens then we don't really know if it's the attachments
      // array or errors array to blame (it's probably attachments though).
      // Either way we can use the replayRecord to show some metadata, and then
      // put an error message below it.
      return new ReplayReader({
        attachments: [],
        errors: [],
        feedbackEvents,
        fetching,
        replayRecord,
        clipWindow,
        eventTimestampMs,
      });
    }
  }

  private constructor({
    attachments,
    errors,
    feedbackEvents,
    fetching,
    replayRecord,
    clipWindow,
    eventTimestampMs,
  }: RequiredNotNull<ReplayReaderParams>) {
    this._cacheKey = 'replayReader-' + Math.random().toString(36).substring(2, 12);
    this._fetching = fetching;

    if (replayRecord.is_archived) {
      this._replayRecord = replayRecord;
      const archivedReader = new Proxy(this, {
        get(_target, prop, _receiver) {
          if (prop === 'getReplay') {
            return () => replayRecord;
          }
          return () => {};
        },
      });
      return archivedReader;
    }

    const {breadcrumbFrames, optionFrame, rrwebFrames, spanFrames, videoFrames} =
      hydrateFrames(attachments);

    let readerReplayRecord = replayRecord;

    if (localStorageWrapper.getItem('REPLAY-BACKEND-TIMESTAMPS') !== '1') {
      // TODO(replays): We should get correct timestamps from the backend instead
      // of having to fix them up here.
      const {startTimestampMs, endTimestampMs} = replayTimestamps(
        replayRecord,
        rrwebFrames,
        breadcrumbFrames,
        spanFrames
      );

      this.timestampDeltas = {
        startedAtDelta: startTimestampMs - replayRecord.started_at.getTime(),
        finishedAtDelta: endTimestampMs - replayRecord.finished_at.getTime(),
      };

      const startedAt = new Date(startTimestampMs);
      const finishedAt = new Date(endTimestampMs);
      readerReplayRecord = {
        ...replayRecord,
        started_at: startedAt,
        finished_at: finishedAt,
        duration: duration(finishedAt.getTime() - startedAt.getTime()),
      };
    }

    // Hydrate the data we were given
    this._replayRecord = readerReplayRecord;
    // Errors don't need to be sorted here, they will be merged with breadcrumbs
    // and spans in the getter and then sorted together.
    const {errorFrames, feedbackFrames} = hydrateErrors(
      this._replayRecord,
      errors,
      feedbackEvents
    );
    this._errors = errorFrames.sort(sortFrames);
    // RRWeb Events are not sorted here, they are fetched in sorted order.
    this._sortedRRWebEvents = rrwebFrames;
    this._videoEvents = videoFrames.sort((a, b) => a.timestamp - b.timestamp);
    // Breadcrumbs must be sorted. Crumbs like `slowClick` and `multiClick` will
    // have the same timestamp as the click breadcrumb, but will be emitted a
    // few seconds later.
    this._sortedBreadcrumbFrames = hydrateBreadcrumbs(
      this._replayRecord,
      breadcrumbFrames
    )
      .concat(feedbackFrames)
      .sort(sortFrames);
    // Spans must be sorted so components like the Timeline and Network Chart
    // can have an easier time to render.
    this._sortedSpanFrames = hydrateSpans(this._replayRecord, spanFrames).sort(
      sortFrames
    );
    this._optionFrame = optionFrame;

    // Insert extra records to satisfy minimum requirements for the UI
    // e.g. we have buffered events from browser that happen *before* replay
    // recording is started these can show up in the timeline (navigation) and
    // in Network table
    //
    // We fake the start time so that the timelines of these UI components and
    // the replay recording all match up
    this._sortedBreadcrumbFrames.unshift(replayInitBreadcrumb(this._replayRecord));
    const startTimestampMs = this._replayRecord.started_at.getTime();
    const firstMeta = rrwebFrames.find(frame => frame.type === EventType.Meta);
    const firstSnapshot = rrwebFrames.find(
      frame => frame.type === EventType.FullSnapshot
    );
    if (firstMeta && firstSnapshot && firstMeta.timestamp > startTimestampMs) {
      this._sortedRRWebEvents.unshift({...firstSnapshot, timestamp: startTimestampMs});
      this._sortedRRWebEvents.unshift({...firstMeta, timestamp: startTimestampMs});
    }

    this._sortedRRWebEvents.push(recordingEndFrame(this._replayRecord));

    this._duration = this._replayRecord.duration;

    if (clipWindow) {
      this._applyClipWindow(
        this._moveClipBeforeFeedbackWidget({
          clipWindow,
          eventTimestampMs,
          feedbackEvents,
          feedbackFrames,
        }),
        eventTimestampMs
      );
    }
  }

  public timestampDeltas = {startedAtDelta: 0, finishedAtDelta: 0};

  private _cacheKey: string;
  private _duration: Duration = duration(0);
  private _errors: ErrorFrame[] = [];
  private _fetching = true;
  private _optionFrame: undefined | OptionFrame;
  private _replayRecord: HydratedReplayRecord;
  private _sortedBreadcrumbFrames: BreadcrumbFrame[] = [];
  private _sortedRRWebEvents: RecordingFrame[] = [];
  private _sortedSpanFrames: SpanFrame[] = [];
  private _startOffsetMs = 0;
  private _videoEvents: VideoEvent[] = [];
  private _clipWindow: ClipWindow | undefined = undefined;
  private _errorBeforeReplayStart = false;
  private _replayerQuery: ReturnType<
    typeof replayerDomQuery<ReplayFrame | RecordingFrame, Extraction>
  > | null = null;

  /**
   * When the clip ends at a feedback sent from the SDK's feedback widget, shift
   * it earlier so it ends right before the widget opened, keeping its length.
   * The clip then shows what happened before the user wrote feedback, instead
   * of the writing.
   */
  private _moveClipBeforeFeedbackWidget = ({
    clipWindow,
    eventTimestampMs,
    feedbackEvents,
    feedbackFrames,
  }: {
    clipWindow: ClipWindow;
    eventTimestampMs: number | undefined;
    feedbackEvents: FeedbackEvent[] | undefined;
    feedbackFrames: BreadcrumbFrame[];
  }): ClipWindow => {
    const submittedAtMs = clipWindow.endTimestampMs;
    if (submittedAtMs !== eventTimestampMs) {
      return clipWindow;
    }

    const feedbackFrame = feedbackFrames
      .filter(isFeedbackFrame)
      .find(frame => frame.timestampMs === submittedAtMs);
    const feedbackEvent = feedbackEvents?.find(
      event => event.id === feedbackFrame?.data.eventId
    );
    if (feedbackEvent?.contexts?.feedback?.source !== 'widget') {
      return clipWindow;
    }

    const openedAtMs =
      this._sortedBreadcrumbFrames.findLast(
        frame =>
          frame.category === 'sentry.feedback.open' && frame.timestampMs <= submittedAtMs
      )?.timestampMs ??
      // For SDKs older than getsentry/sentry-javascript#27185 (Dec 2026), which
      // don't send the breadcrumb. Consider removing around Dec 2027.
      getFeedbackWidgetOpenedAtMs({rrwebFrames: this._sortedRRWebEvents, submittedAtMs});
    if (openedAtMs === undefined) {
      return clipWindow;
    }
    // The dialog renders at the same moment the widget opens.
    const endTimestampMs = openedAtMs - 1;
    // Keep the clip when nothing was recorded before the widget opened.
    if (endTimestampMs <= this._replayRecord.started_at.getTime()) {
      return clipWindow;
    }

    const shiftMs = submittedAtMs - endTimestampMs;
    return {startTimestampMs: clipWindow.startTimestampMs - shiftMs, endTimestampMs};
  };

  private _applyClipWindow = (clipWindow: ClipWindow, eventTimestampMs?: number) => {
    let clipStartTimestampMs: number;
    let clipEndTimestampMs: number;
    const replayStart = this._replayRecord.started_at.getTime();
    const replayEnd = this._replayRecord.finished_at.getTime();

    // An event before the replay started still describes a moment in it, so it
    // keeps its own handling below rather than being treated as out of range.
    const isEventBeforeReplayStart = Boolean(
      eventTimestampMs && eventTimestampMs < replayStart
    );

    // Nothing guarantees the requested window has anything to do with this
    // replay. Seer has the model supply the event timestamp as free text, and
    // it has landed minutes past the end of the recording; a window that misses
    // the replay entirely clamps both edges onto the same instant and leaves a
    // zero-length clip. Downstream that reads as "nothing to play" — callers
    // branch on `getDurationMs() <= 0` and render a static preview instead of
    // the player — so the whole replay is both the honest answer and the useful
    // one. A window that merely overhangs one end still clips to the overlap.
    const isRealTimeRange =
      Number.isFinite(clipWindow.startTimestampMs) &&
      Number.isFinite(clipWindow.endTimestampMs);
    const overlapsReplay =
      clipWindow.startTimestampMs < replayEnd && clipWindow.endTimestampMs > replayStart;

    if (!isEventBeforeReplayStart && !(isRealTimeRange && overlapsReplay)) {
      // Only once the replay is loaded: `replayTimestamps()` widens these bounds
      // as attachments arrive, so a window that misses a half-loaded replay can
      // still turn out to be clippable.
      if (!this._fetching) {
        reportUnusableClipWindow(
          isRealTimeRange ? 'outside_replay' : 'invalid_timestamps',
          {
            clipWindow,
            eventTimestampMs,
            replayEnd,
            replayStart,
            replayId: this._replayRecord.id,
          }
        );
      }
      return;
    }

    if (isEventBeforeReplayStart) {
      // error event for this clip is before the replay started.
      // use the start of the replay as the start of the clip.
      // set the clip to be at most 10 seconds long.
      clipStartTimestampMs = replayStart;
      clipEndTimestampMs = Math.min(replayStart + EVENT_BEFORE_REPLAY_CLIP_MS, replayEnd);
      this._errorBeforeReplayStart = true;
    } else {
      clipStartTimestampMs = clamp(clipWindow.startTimestampMs, replayStart, replayEnd);
      clipEndTimestampMs = clamp(
        clipWindow.endTimestampMs,
        clipStartTimestampMs,
        replayEnd
      );
    }

    const clipDuration = clipEndTimestampMs - clipStartTimestampMs;
    // Non-zero unless the replay itself has no duration, which the window
    // check above cannot do anything about.
    this._duration = duration(clipDuration);

    // For video replays, we need to bypass setting the global offset (_startOffsetMs)
    // because it messes with the playback time by causing it
    // to become negative sometimes. Instead we pass a clip window directly into
    // the video player, which runs on an external timer
    if (this.isVideoReplay()) {
      this._clipWindow = {
        startTimestampMs: clipStartTimestampMs,
        endTimestampMs: clipEndTimestampMs,
      };

      // Trim error frames and update offsets so they show inside the clip window
      // Do this in here since we bypass setting the global offset
      // Eventually when we have video breadcrumbs we'll probably need to trim them here too

      const updateVideoFrameOffsets = <T extends {offsetMs: number}>(frames: T[]) => {
        const offset = clipStartTimestampMs - this._replayRecord.started_at.getTime();

        return frames.map(frame => ({...frame, offsetMs: frame.offsetMs - offset}));
      };

      this._errors = updateVideoFrameOffsets(
        this._trimFramesToClipWindow(
          this._errors,
          clipStartTimestampMs,
          clipEndTimestampMs
        )
      );

      return;
    }

    // For RRWeb frames we only trim from the end because playback will
    // not work otherwise. The start offset is used to begin playback at
    // the correct time.
    this._sortedRRWebEvents = this._sortedRRWebEvents.filter(
      frame => frame.timestamp <= clipEndTimestampMs
    );
    this._sortedRRWebEvents.push(clipEndFrame(clipEndTimestampMs));

    this._startOffsetMs = clipStartTimestampMs - this._replayRecord.started_at.getTime();

    // We also only trim from the back for breadcrumbs/spans to keep
    // historical information about the replay, such as the current URL.
    this._sortedBreadcrumbFrames = this._updateFrameOffsets(
      this._trimFramesToClipWindow(
        this._sortedBreadcrumbFrames,
        this._replayRecord.started_at.getTime(),
        clipEndTimestampMs
      )
    );
    this._sortedSpanFrames = this._updateFrameOffsets(
      this._trimFramesToClipWindow(
        this._sortedSpanFrames,
        this._replayRecord.started_at.getTime(),
        clipEndTimestampMs
      )
    );

    this._errors = this._updateFrameOffsets(
      this._trimFramesToClipWindow(this._errors, clipStartTimestampMs, clipEndTimestampMs)
    );
  };

  /**
   * Filters out frames that are outside of the supplied window
   */
  _trimFramesToClipWindow = <T extends {timestampMs: number}>(
    frames: T[],
    startTimestampMs: number,
    endTimestampMs: number
  ) => {
    return frames.filter(
      frame =>
        frame.timestampMs >= startTimestampMs && frame.timestampMs <= endTimestampMs
    );
  };

  /**
   * Updates the offsetMs of all frames to be relative to the start of the clip window
   */
  _updateFrameOffsets = <T extends {offsetMs: number}>(frames: T[]) => {
    return frames.map(frame => ({
      ...frame,
      offsetMs: frame.offsetMs - this.getStartOffsetMs(),
    }));
  };

  toJSON = () => this._cacheKey;

  processingErrors = memoize(() => {
    return [
      this.getRRWebFrames().length < 2
        ? `Replay has ${this.getRRWebFrames().length} frames`
        : null,
      this.getRRWebFrames().some(frame => frame.type === EventType.Meta)
        ? null
        : MISSING_META_ERROR,
      this.isVideoReplay() ||
      this.getRRWebFrames().some(frame => frame.type === EventType.FullSnapshot)
        ? null
        : MISSING_FULL_SNAPSHOT_ERROR,
      this.getRRWebFrames().some(hasStringifiedArrays) ? STRINGIFIED_ARRAYS_ERROR : null,
    ].filter(defined);
  });
  hasProcessingErrors = () => {
    return this.processingErrors().length;
  };

  /**
   * Processing errors only break the player. The other tabs read breadcrumbs,
   * spans, and errors, so the page stays useful while any of those exist.
   */
  hasTimelineData = memoize(
    () =>
      this.getRRWebFrames().some(frame => frame.type !== EventType.Custom) ||
      this._sortedBreadcrumbFrames.some(frame => frame.category !== 'replay.init') ||
      this._sortedSpanFrames.length > 0 ||
      this._errors.length > 0
  );

  isMissingFullSnapshot = () =>
    this.processingErrors().includes(MISSING_FULL_SNAPSHOT_ERROR);

  isMissingMeta = () => this.processingErrors().includes(MISSING_META_ERROR);

  isRecordingStringified = () =>
    this.processingErrors().includes(STRINGIFIED_ARRAYS_ERROR);

  domQuery = () => {
    if (this._replayerQuery) {
      return this._replayerQuery;
    }

    this._replayerQuery = replayerDomQuery({
      rrwebEvents: this.getRRWebFramesForDomExtraction(),
      startTimestampMs: this.getReplay().started_at.getTime() ?? 0,
      onVisitFrame: extractDomNodes.onVisitFrame,
    });

    return this._replayerQuery;
  };

  getDomNodesForFrame = ({frame}: {frame: ReplayFrame}): Extraction | null => {
    if (this._fetching) {
      return null;
    }
    return this.domQuery()?.getResult(frame) ?? null;
  };

  getClipWindow = () => this._clipWindow;

  /**
   * @returns Duration of Replay (milliseonds)
   */
  getDurationMs = () => {
    return this._duration.asMilliseconds();
  };

  /**
   * @returns Whether the error happened before the replay started
   */
  getErrorBeforeReplayStart = () => this._errorBeforeReplayStart;

  getStartOffsetMs = () => this._startOffsetMs;

  getStartTimestampMs = () => {
    // For video replays we bypass setting the global _startOffsetMs
    // because it messes with the player time by causing it to
    // be negative in some cases, but we still need that calculated value here
    const start =
      this.isVideoReplay() && this._clipWindow
        ? this._clipWindow?.startTimestampMs - this._replayRecord.started_at.getTime()
        : this._startOffsetMs;

    return this._replayRecord.started_at.getTime() + start;
  };

  getReplay = () => {
    return this._replayRecord;
  };

  getRRWebFrames = () => this._sortedRRWebEvents;

  clampNextFrame = (currEvent: eventWithTime, nextEvent: eventWithTime) => {
    nextEvent.timestamp = Math.max(nextEvent.timestamp, currEvent.timestamp + 750);
  };

  getRRWebFramesWithSnapshots = memoize(() => {
    const eventsWithSnapshots: RecordingFrame[] = [];
    const events = this._sortedRRWebEvents;

    events.forEach((e, index) => {
      // For taps, sometimes the timestamp difference between TouchStart
      // and TouchEnd is too small. This clamps the tap to a min time
      // if the difference is less, so that the rrweb tap is visible and obvious.
      if (isTouchStartFrame(e) && index < events.length - 2) {
        const nextEvent = events[index + 1]!;
        if (isTouchEndFrame(nextEvent)) {
          this.clampNextFrame(e, nextEvent);
        }

        // Do the same thing if the next event is a TouchMove
        if (isTouchMoveFrame(nextEvent)) {
          this.clampNextFrame(e, nextEvent);

          if (index < events.length - 3) {
            const nextNextEvent = events[index + 2]!;
            if (isTouchEndFrame(nextNextEvent)) {
              this.clampNextFrame(nextEvent, nextNextEvent);
            }
          }
        }
      }
      eventsWithSnapshots.push(e);
      if (isMetaFrame(e)) {
        // Create a mock full snapshot event, in order to render rrweb gestures properly
        // Need to add one for every meta event we see
        // The hardcoded data.node.id here should match the ID of the data being sent
        // in the `positions` arrays
        eventsWithSnapshots.push({
          type: EventType.FullSnapshot,
          data: {
            node: {
              type: NodeType.Document,
              childNodes: [
                {
                  type: NodeType.DocumentType,
                  id: 1,
                  name: 'html',
                  publicId: '',
                  systemId: '',
                },
                {
                  type: NodeType.Element,
                  id: 2,
                  tagName: 'html',
                  attributes: {lang: 'en'},
                  childNodes: [],
                },
              ],
              id: 0,
            },
            initialOffset: {top: 0, left: 0},
          },
          timestamp: e.timestamp,
        });
      }
    });
    return eventsWithSnapshots;
  });

  /**
   * Do not include style mutation content as they can cause perf problems when
   * used in replayStepper. However, we need to keep the nodes itself as to not affect the tree structure.
   *
   * Skip media interaction events as they are unnecessary to the
   * stepper. Prevents errors with `play()` (https://developer.chrome.com/blog/play-request-was-interrupted)
   */
  getRRWebFramesForDomExtraction = memoize(() => {
    return this.getRRWebFrames()
      .filter(
        ({data, type}) =>
          type !== EventType.IncrementalSnapshot ||
          data.source !== IncrementalSource.MediaInteraction
      )
      .map(e => {
        if (
          e.type === EventType.IncrementalSnapshot &&
          'source' in e.data &&
          e.data.source === IncrementalSource.Mutation
        ) {
          return {
            ...e,
            data: {
              ...e.data,
              adds: e.data.adds.map(add => {
                if (add.node.type === 3 && add.node.isStyle) {
                  return {...add, node: {...add.node, textContent: ''}};
                }

                if (add.node.type === 2 && add.node.tagName === 'style') {
                  return {...add, node: {...add.node, attributes: {}, childNodes: []}};
                }

                return add;
              }),
            },
          };
        }
        return e;
      });
  });

  getRRwebTouchEvents = memoize(() =>
    this.getRRWebFramesWithSnapshots().filter(
      e => isTouchEndFrame(e) || isTouchStartFrame(e)
    )
  );

  getBreadcrumbFrames = () => this._sortedBreadcrumbFrames;

  getRRWebMutations = () =>
    this._sortedRRWebEvents.filter(
      event =>
        [EventType.IncrementalSnapshot].includes(event.type) &&
        [IncrementalSource.Mutation].includes(
          (event as incrementalSnapshotEvent).data.source
        ) // filter only for mutation events
    );

  getErrorFrames = () => this._errors;

  getConsoleFrames = memoize(() =>
    this._sortedBreadcrumbFrames.filter(frame => isConsoleFrame(frame))
  );

  getNavigationFrames = memoize(() =>
    [
      ...this._sortedBreadcrumbFrames.filter(frame => frame.category === 'replay.init'),
      ...this._sortedSpanFrames.filter(frame => frame.op.startsWith('navigation.')),
    ].sort(sortFrames)
  );

  getMobileNavigationFrames = memoize(() =>
    this._sortedBreadcrumbFrames
      .filter(frame => ['replay.init', 'navigation'].includes(frame.category))
      .toSorted(sortFrames)
  );

  getNetworkFrames = memoize(() =>
    this._sortedSpanFrames.filter(
      frame => frame.op.startsWith('navigation.') || frame.op.startsWith('resource.')
    )
  );

  getMemoryFrames = memoize(() => this._sortedSpanFrames.filter(isMemoryFrame));

  getCustomFrames = memoize(() =>
    this._sortedBreadcrumbFrames.filter(
      frame => !BreadcrumbCategories.includes(frame.category)
    )
  );

  getChapterFrames = memoize(() =>
    this._trimFramesToClipWindow(
      [
        ...this.getPerfFrames(),
        ...this.getWebVitalFrames(),
        ...this.getCustomFrames(),
        ...this._sortedBreadcrumbFrames.filter(frame =>
          [
            'replay.hydrate-error',
            'replay.init',
            'replay.mutations',
            'feedback',
            'device.battery',
            'device.connectivity',
            'device.orientation',
            'app.foreground',
            'app.background',
          ].includes(frame.category)
        ),
        ...this._errors,
      ].sort(sortFrames),
      this.getStartTimestampMs(),
      this.getStartTimestampMs() + this.getDurationMs()
    )
  );

  getSummaryChapterFrames = memoize(() => {
    return [
      ...this.getPerfFrames(),
      ...this.getCustomFrames(),
      ...this._sortedBreadcrumbFrames.filter(frame =>
        [
          'replay.hydrate-error',
          'replay.mutations',
          'feedback',
          'device.battery',
          'device.connectivity',
          'device.orientation',
          'app.foreground',
          'app.background',
        ].includes(frame.category)
      ),
      ...this._errors,
    ].sort(sortFrames);
  });

  getPerfFrames = memoize(() => {
    const crumbs = removeDuplicateClicks(
      this._sortedBreadcrumbFrames.filter(
        frame =>
          ['navigation', 'ui.click', 'ui.tap', 'ui.swipe', 'ui.scroll'].includes(
            frame.category
          ) ||
          (isSlowClickFrame(frame) && (isDeadClick(frame) || isDeadRageClick(frame)))
      )
    );
    const spans = this._sortedSpanFrames.filter(frame =>
      frame.op.startsWith('navigation.')
    );
    const uniqueCrumbs = removeDuplicateNavCrumbs(crumbs, spans);
    return [...uniqueCrumbs, ...spans].sort(sortFrames);
  });

  getWebVitalFrames = memoize(() => {
    // sort by largest timestamp first to easily find the last CLS in a burst
    const allWebVitals = this._sortedSpanFrames.filter(isWebVitalFrame).reverse();
    let lastTimestamp = 0;
    const groupedCls: WebVitalFrame[] = [];

    for (const frame of allWebVitals) {
      if (isCLSFrame(frame)) {
        if (lastTimestamp === frame.timestampMs) {
          groupedCls.push(frame);
        } else {
          lastTimestamp = frame.timestampMs;
        }
      }
    }
    return allWebVitals
      .filter(
        frame => !groupedCls.includes(frame) && frame.description !== 'first-input-delay'
      )
      .reverse();
  });

  getVideoEvents = () => this._videoEvents;

  getSDKOptions = () => this._optionFrame;

  /**
   * Checks the replay to see if user has any canvas elements in their
   * application. Needed to inform them that we now support canvas in replays.
   */
  hasCanvasElementInReplay = memoize(() => {
    return Boolean(this._sortedRRWebEvents.filter(findCanvas).length);
  });

  isFetching = () => this._fetching;

  isVideoReplay = () => this.getVideoEvents().length > 0;

  isNetworkCaptureBodySetup = () => Boolean(this.getSDKOptions()?.networkCaptureBodies);

  isNetworkDetailsSetup = memoize(() => {
    const sdkOptions = this.getSDKOptions();
    if (sdkOptions) {
      return sdkOptions.networkDetailHasUrls;
    }

    // Network data was added in JS SDK 7.50.0 while sdkConfig was added in v7.51.1
    // So even if we don't have the config object, we should still fallback and
    // look for spans with network data, as that means things are setup!
    return this.getNetworkFrames().some(
      frame =>
        // We'd need to `filter()` before calling `some()` in order for TS to be happy
        // @ts-expect-error TS(2339): Property 'request' does not exist on type 'WebVita... Remove this comment to see the full error message
        Object.keys(frame?.data?.request?.headers ?? {}).length ||
        // @ts-expect-error TS(2339): Property 'response' does not exist on type 'WebVit... Remove this comment to see the full error message
        Object.keys(frame?.data?.response?.headers ?? {}).length
    );
  });
}

function findCanvas(event: RecordingFrame) {
  if (event.type === EventType.FullSnapshot) {
    return findCanvasInSnapshot(event);
  }

  if (event.type === EventType.IncrementalSnapshot) {
    return findCanvasInMutation(event);
  }

  return false;
}

/**
 * Some recordings arrive with their nested rrweb arrays encoded as JSON strings,
 * likely because a script on the recorded page changes how `JSON.stringify`
 * serializes arrays.
 */
function hasStringifiedArrays(frame: RecordingFrame) {
  if (frame.type === EventType.FullSnapshot) {
    const {node} = frame.data;
    return 'childNodes' in node && typeof node.childNodes === 'string';
  }
  if (
    frame.type === EventType.IncrementalSnapshot &&
    frame.data.source === IncrementalSource.Mutation
  ) {
    return typeof frame.data.adds === 'string' || typeof frame.data.removes === 'string';
  }
  return false;
}

function findCanvasInMutation(event: incrementalSnapshotEvent) {
  if (
    event.data.source !== IncrementalSource.Mutation ||
    !Array.isArray(event.data.adds)
  ) {
    return false;
  }

  return event.data.adds.find(
    add => add.node?.type === 2 && add.node.tagName === 'canvas'
  );
}

// @ts-expect-error TS(7023): 'findCanvasInChildNodes' implicitly has return typ... Remove this comment to see the full error message
function findCanvasInChildNodes(nodes: serializedNodeWithId[]) {
  // Malformed recordings can have a non-array `childNodes`, and this runs while
  // segments are still loading, before processing errors hide the player.
  if (!Array.isArray(nodes)) {
    return false;
  }
  return nodes.find(
    node =>
      node.type === 2 &&
      (node.tagName === 'canvas' || findCanvasInChildNodes(node.childNodes || []))
  );
}

function findCanvasInSnapshot(event: fullSnapshotEvent) {
  if (event.data.node.type !== 0) {
    return false;
  }

  return findCanvasInChildNodes(event.data.node.childNodes);
}
