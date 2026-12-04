import {NativeContent} from 'sentry/components/events/interfaces/crashContent/stackTrace/nativeContent';
import {findBestThread} from 'sentry/components/events/interfaces/threads/threadSelector/findBestThread';
import {isStacktraceNewestFirst} from 'sentry/components/events/interfaces/utils';
import {FrameContent} from 'sentry/components/stackTrace/frame/frameContent';
import {NativeStackTracePreview} from 'sentry/components/stackTrace/native/nativeStackTracePreview';
import {StackTraceViewStateProvider} from 'sentry/components/stackTrace/stackTraceContext';
import {StackTraceFrames} from 'sentry/components/stackTrace/stackTraceFrames';
import {StackTraceProvider} from 'sentry/components/stackTrace/stackTraceProvider';
import type {Entry, Event, ExceptionValue} from 'sentry/types/event';
import {EntryType} from 'sentry/types/event';
import type {StacktraceType} from 'sentry/types/stacktrace';
import {isNativePlatform} from 'sentry/utils/platform';
import {useOrganization} from 'sentry/utils/useOrganization';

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

export function IssueStackTracePreview({
  collapseAll = true,
  event,
  stacktrace,
  groupingCurrentLevel,
  maxDepth,
}: {
  event: Event;
  stacktrace: StacktraceType;
  collapseAll?: boolean;
  groupingCurrentLevel?: number;
  maxDepth?: number;
}) {
  const organization = useOrganization();
  const framePlatform = stacktrace.frames?.find(frame => frame.platform)?.platform;
  const platform = framePlatform ?? event.platform ?? 'other';

  if (isNativePlatform(platform)) {
    if (organization.features.includes('issue-details-native-stack-trace')) {
      return (
        <NativeStackTracePreview
          collapseAll={collapseAll}
          event={event}
          stacktrace={stacktrace}
          platform={platform}
          maxDepth={maxDepth}
          groupingCurrentLevel={groupingCurrentLevel}
        />
      );
    }

    return (
      <NativeContent
        data={stacktrace}
        event={event}
        groupingCurrentLevel={groupingCurrentLevel}
        includeSystemFrames={stacktrace.frames?.every(frame => !frame.inApp) ?? false}
        isHoverPreviewed
        maxDepth={maxDepth}
        newestFirst={isStacktraceNewestFirst()}
        platform={platform}
      />
    );
  }

  return (
    <StackTraceViewStateProvider
      platform={event.platform}
      defaultView={stacktrace.frames?.some(frame => frame.inApp) ? 'app' : 'full'}
      defaultIsNewestFirst={isStacktraceNewestFirst()}
    >
      <StackTraceProvider
        event={event}
        stacktrace={stacktrace}
        maxDepth={maxDepth}
        collapseAll={collapseAll}
      >
        <StackTraceFrames
          borderless
          frameActionsComponent={IssueFrameActions}
          frameContextComponent={FrameContent}
        />
      </StackTraceProvider>
    </StackTraceViewStateProvider>
  );
}
