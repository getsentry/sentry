import {
  getStacktracePlatform,
  isStacktraceNewestFirst,
} from 'sentry/components/events/interfaces/utils';
import {StackTraceDisplayOptionsProvider} from 'sentry/components/stackTrace/displayOptionsContext';
import {findBestThread} from 'sentry/components/stackTrace/issueThreadStackTrace/threadSelector/findBestThread';
import {NativeIssueFrameActions} from 'sentry/components/stackTrace/native/frame/actions/nativeIssueActions';
import {StackTraceFrameList} from 'sentry/components/stackTrace/stackTraceFrameList';
import type {Entry, Event, ExceptionValue} from 'sentry/types/event';
import {EntryType} from 'sentry/types/event';
import type {StacktraceType} from 'sentry/types/stacktrace';
import {isNativePlatform} from 'sentry/utils/platform';

import {IssueFrameActions} from './issueFrameActions';

export function getStackTracePreviewData(
  event: Event
): {stacktrace: StacktraceType; exception?: ExceptionValue} | null {
  const entries: readonly Entry[] = event.entries;
  const exceptions =
    entries.find(entry => entry.type === EntryType.EXCEPTION)?.data?.values ?? [];
  const exceptionsWithStacktrace = exceptions.filter(
    value => value.stacktrace?.frames?.length
  );

  const exception = isStacktraceNewestFirst()
    ? exceptionsWithStacktrace.at(-1)
    : exceptionsWithStacktrace[0];

  if (exception?.stacktrace) {
    return {stacktrace: exception.stacktrace, exception};
  }

  const threads =
    entries.find(entry => entry.type === EntryType.THREADS)?.data?.values ?? [];
  const bestThread = findBestThread(
    threads.filter(thread => thread.stacktrace?.frames?.length)
  );
  if (bestThread?.stacktrace) {
    return {stacktrace: bestThread.stacktrace};
  }

  const standalone = entries.find(entry => entry.type === EntryType.STACKTRACE)?.data;
  return standalone?.frames?.length ? {stacktrace: standalone} : null;
}

interface IssueStackTracePreviewProps {
  event: Event;
  stacktrace: StacktraceType;
  collapseAll?: boolean;
  groupingCurrentLevel?: number;
  maxDepth?: number;
}

/** Borderless stack trace for the inbox, hovercards, and quick context. */
export function IssueStackTracePreview({
  collapseAll = true,
  event,
  groupingCurrentLevel,
  maxDepth,
  stacktrace,
}: IssueStackTracePreviewProps) {
  const platform = getStacktracePlatform(event, stacktrace);
  const isNative = isNativePlatform(platform);
  const hasInAppFrames = stacktrace.frames?.some(frame => frame.inApp);

  return (
    <StackTraceDisplayOptionsProvider
      platform={platform}
      defaultIsNewestFirst={isStacktraceNewestFirst()}
      defaultView={hasInAppFrames ? 'app' : 'full'}
    >
      <StackTraceFrameList
        borderless
        collapseAll={collapseAll}
        event={event}
        frameActionsComponent={isNative ? NativeIssueFrameActions : IssueFrameActions}
        groupingCurrentLevel={groupingCurrentLevel}
        maxDepth={maxDepth}
        isHoverPreviewed
        platform={platform}
        stacktrace={stacktrace}
      />
    </StackTraceDisplayOptionsProvider>
  );
}
