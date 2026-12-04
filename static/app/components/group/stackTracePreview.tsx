import {useMemo} from 'react';

import {Content as StackTraceContent} from 'sentry/components/events/interfaces/crashContent/stackTrace/content';
import {NativeContent} from 'sentry/components/events/interfaces/crashContent/stackTrace/nativeContent';
import {findBestThread} from 'sentry/components/events/interfaces/threads/threadSelector/findBestThread';
import {isStacktraceNewestFirst} from 'sentry/components/events/interfaces/utils';
import {IssueStackTracePreview} from 'sentry/components/stackTrace/issueStackTrace/issueStackTracePreview';
import {NativeStackTracePreview} from 'sentry/components/stackTrace/native/nativeStackTracePreview';
import type {Event, ExceptionValue, Thread} from 'sentry/types/event';
import {EntryType} from 'sentry/types/event';
import type {StacktraceType} from 'sentry/types/stacktrace';
import {isNativePlatform} from 'sentry/utils/platform';
import {useOrganization} from 'sentry/utils/useOrganization';

export function getStackTracePreviewData(
  event: Event
): {stacktrace: StacktraceType; exception?: ExceptionValue} | null {
  const exceptions: ExceptionValue[] =
    event.entries.find(entry => entry.type === EntryType.EXCEPTION)?.data?.values ?? [];
  const exceptionsWithStacktrace = exceptions.filter(
    value => value.stacktrace?.frames?.length
  );

  const exception = isStacktraceNewestFirst()
    ? exceptionsWithStacktrace.at(-1)
    : exceptionsWithStacktrace[0];

  if (exception?.stacktrace) {
    return {stacktrace: exception.stacktrace, exception};
  }

  const threads: Thread[] =
    event.entries.find(e => e.type === EntryType.THREADS)?.data?.values ?? [];
  const bestThread = findBestThread(
    threads.filter(thread => thread.stacktrace?.frames?.length)
  );
  if (bestThread?.stacktrace) {
    return {stacktrace: bestThread.stacktrace};
  }

  const standalone = event.entries.find(
    entry => entry.type === EntryType.STACKTRACE
  )?.data;
  return standalone?.frames?.length ? {stacktrace: standalone} : null;
}

export function StackTracePreviewContent({
  collapseAll,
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
  const includeSystemFrames = useMemo(() => {
    return stacktrace?.frames?.every(frame => !frame.inApp) ?? false;
  }, [stacktrace]);

  const framePlatform = stacktrace?.frames?.find(frame => !!frame.platform)?.platform;
  const platform = framePlatform ?? event.platform ?? 'other';
  const newestFirst = isStacktraceNewestFirst();

  const commonProps = {
    data: stacktrace,
    includeSystemFrames,
    maxDepth,
    platform,
    newestFirst,
    event,
    isHoverPreviewed: true,
  } satisfies
    | Partial<React.ComponentProps<typeof NativeContent>>
    | Partial<React.ComponentProps<typeof StackTraceContent>>;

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

    return <NativeContent {...commonProps} groupingCurrentLevel={groupingCurrentLevel} />;
  }

  return (
    <IssueStackTracePreview
      collapseAll={collapseAll}
      event={event}
      stacktrace={stacktrace}
      maxDepth={maxDepth}
    />
  );
}
