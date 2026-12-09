import {Fragment, lazy, useMemo} from 'react';

import {LazyLoad} from 'sentry/components/lazyLoad';
import {IssueStackTrace} from 'sentry/components/stackTrace/issueStackTrace';
import {getOrderedExceptions} from 'sentry/components/stackTrace/issueStackTrace/utils';
import {IssueThreadStackTrace} from 'sentry/components/stackTrace/issueThreadStackTrace';
import type {Event, ExceptionValue} from 'sentry/types/event';
import {EntryType} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {defined} from 'sentry/utils/defined';
import {getConfigForIssueType} from 'sentry/utils/issueTypeConfig';
import {SectionKey} from 'sentry/views/issueDetails/context';
import {getHangProfileData} from 'sentry/views/issueDetails/metricKitHangProfileData';

import {EntryErrorBoundary} from './entryErrorBoundary';

// Only MetricKit hang events have a profile, and it brings the flamegraph renderer.
const LazyMetricKitHangProfileSection = lazy(() =>
  import('sentry/views/issueDetails/metricKitHangProfileSection').then(module => ({
    default: module.MetricKitHangProfileSection,
  }))
);

interface EventStackTraceProps {
  event: Event;
  group: Group;
  projectSlug: Project['slug'];
  /** Use a local initial section state instead of saved collapse preferences. */
  initialCollapse?: boolean;
}

function getEventStackTraceData(event: Event, group: Group) {
  const issueTypeConfig = getConfigForIssueType(group, group.project);
  const threads = event.entries.findLast(entry => entry.type === EntryType.THREADS);
  let exception = event.entries.findLast(entry => entry.type === EntryType.EXCEPTION);
  let stacktrace = event.entries.findLast(entry => entry.type === EntryType.STACKTRACE);
  const mechanism = event.tags?.find(({key}) => key === 'mechanism')?.value;
  const hangProfileData =
    mechanism === 'mx_hang_diagnostic' ? getHangProfileData(event) : null;

  if (
    exception &&
    !getOrderedExceptions(exception.data.values ?? [], false, 'app').length
  ) {
    exception = undefined;
  }
  if (!issueTypeConfig.stacktrace.enabled || !stacktrace?.data.frames?.length) {
    stacktrace = undefined;
  }

  return {exception, stacktrace, threads, hangProfileData};
}

export function hasEventStackTrace(event: Event, group: Group): boolean {
  return getEventStackTraceSectionKey(event, group) !== null;
}

export function getEventStackTraceSectionKey(
  event: Event,
  group: Group
): SectionKey | null {
  const {exception, stacktrace, threads, hangProfileData} = getEventStackTraceData(
    event,
    group
  );
  if (hangProfileData) {
    return SectionKey.STACKTRACE_FLAMEGRAPH;
  }
  // Threads render the exception inside their own section.
  if (threads) {
    return (threads.data.values?.length ?? 0) > 1
      ? SectionKey.STACKTRACE
      : SectionKey.THREADS;
  }
  if (
    exception &&
    (!stacktrace ||
      exception.data.values?.some(
        (value: ExceptionValue) => value.stacktrace?.frames?.length
      ))
  ) {
    return SectionKey.EXCEPTION;
  }
  return stacktrace ? SectionKey.STACKTRACE : null;
}

export function EventStackTrace({
  event,
  group,
  projectSlug,
  initialCollapse,
}: EventStackTraceProps) {
  const {exception, stacktrace, threads, hangProfileData} = useMemo(
    () => getEventStackTraceData(event, group),
    [event, group]
  );

  if (hangProfileData) {
    return (
      <LazyLoad
        LazyComponent={LazyMetricKitHangProfileSection}
        data={hangProfileData}
        initialCollapse={initialCollapse}
      />
    );
  }

  return (
    <Fragment>
      {defined(exception) && (
        <EntryErrorBoundary type={EntryType.EXCEPTION}>
          <IssueStackTrace
            initialCollapse={initialCollapse}
            event={event}
            values={exception.data.values ?? []}
            projectSlug={projectSlug}
            group={group}
          />
        </EntryErrorBoundary>
      )}
      {defined(stacktrace) && (
        <EntryErrorBoundary type={EntryType.STACKTRACE}>
          <IssueStackTrace
            initialCollapse={initialCollapse}
            event={event}
            stacktrace={stacktrace.data}
            projectSlug={projectSlug}
            group={group}
          />
        </EntryErrorBoundary>
      )}
      {defined(threads) && (
        <EntryErrorBoundary type={EntryType.THREADS}>
          <IssueThreadStackTrace
            initialCollapse={initialCollapse}
            event={event}
            data={threads.data}
            projectSlug={projectSlug}
            group={group}
          />
        </EntryErrorBoundary>
      )}
    </Fragment>
  );
}
