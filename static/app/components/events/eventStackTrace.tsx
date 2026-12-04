import {Fragment, useMemo} from 'react';

import {IssueStackTrace} from 'sentry/components/stackTrace/issueStackTrace';
import {getOrderedExceptions} from 'sentry/components/stackTrace/issueStackTrace/utils';
import {IssueThreadStackTrace} from 'sentry/components/stackTrace/native/issueThreadStackTrace';
import type {Event, ExceptionValue} from 'sentry/types/event';
import {EntryType} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {defined} from 'sentry/utils/defined';
import {getConfigForIssueType} from 'sentry/utils/issueTypeConfig';
import {isNativePlatform} from 'sentry/utils/platform';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SectionKey} from 'sentry/views/issueDetails/context';
import {
  getHangProfileData,
  MetricKitHangProfileSection,
} from 'sentry/views/issueDetails/metricKitHangProfileSection';

import {Exception} from './interfaces/exception';
import {StackTrace} from './interfaces/stackTrace';
import {Threads} from './interfaces/threads';
import {EntryErrorBoundary} from './entryErrorBoundary';

interface EventStackTraceProps {
  event: Event;
  group: Group;
  projectSlug: Project['slug'];
  /** Use a local initial section state instead of saved collapse preferences. */
  initialCollapse?: boolean;
}

function getEventStackTraceData(event: Event, group: Group, organization: Organization) {
  const isNativeEvent = isNativePlatform(event.platform);
  const hasNativeStackTrace = organization.features.includes(
    'issue-details-native-stack-trace'
  );
  const shouldUseNewStackTrace = !isNativeEvent || hasNativeStackTrace;
  const shouldUseNewNativeThreadStackTrace = isNativeEvent && hasNativeStackTrace;
  const issueTypeConfig = getConfigForIssueType(group, group.project);
  const threads = event.entries.findLast(entry => entry.type === EntryType.THREADS);
  let exception = event.entries.findLast(entry => entry.type === EntryType.EXCEPTION);
  let stacktrace = event.entries.findLast(entry => entry.type === EntryType.STACKTRACE);
  const mechanism = event.tags?.find(({key}) => key === 'mechanism')?.value;
  const hangProfileData =
    mechanism === 'mx_hang_diagnostic' ? getHangProfileData(event) : null;

  if (
    shouldUseNewStackTrace &&
    exception &&
    !getOrderedExceptions(exception.data.values ?? [], false, 'app').length
  ) {
    exception = undefined;
  }
  if (
    !issueTypeConfig.stacktrace.enabled ||
    (shouldUseNewStackTrace && !stacktrace?.data.frames?.length)
  ) {
    stacktrace = undefined;
  }

  return {
    exception,
    stacktrace,
    threads,
    hangProfileData,
    shouldUseNewStackTrace,
    shouldUseNewNativeThreadStackTrace,
  };
}

export function hasEventStackTrace(
  event: Event,
  group: Group,
  organization: Organization
): boolean {
  return getEventStackTraceSectionKey(event, group, organization) !== null;
}

export function getEventStackTraceSectionKey(
  event: Event,
  group: Group,
  organization: Organization
): SectionKey | null {
  const {exception, stacktrace, threads, hangProfileData} = getEventStackTraceData(
    event,
    group,
    organization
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
  const organization = useOrganization();
  const {
    exception,
    stacktrace,
    threads,
    hangProfileData,
    shouldUseNewStackTrace,
    shouldUseNewNativeThreadStackTrace,
  } = useMemo(
    () => getEventStackTraceData(event, group, organization),
    [event, group, organization]
  );
  const groupingCurrentLevel = group?.metadata?.current_level;

  if (hangProfileData) {
    return (
      <MetricKitHangProfileSection
        data={hangProfileData}
        initialCollapse={initialCollapse}
      />
    );
  }

  return (
    <Fragment>
      {defined(exception) && (
        <EntryErrorBoundary type={EntryType.EXCEPTION}>
          {shouldUseNewStackTrace ? (
            <IssueStackTrace
              initialCollapse={initialCollapse}
              event={event}
              values={exception.data.values ?? []}
              projectSlug={projectSlug}
              group={group}
            />
          ) : (
            <Exception
              initialCollapse={initialCollapse}
              event={event}
              data={exception.data}
              projectSlug={projectSlug}
              group={group}
              groupingCurrentLevel={groupingCurrentLevel}
            />
          )}
        </EntryErrorBoundary>
      )}
      {defined(stacktrace) && (
        <EntryErrorBoundary type={EntryType.STACKTRACE}>
          {shouldUseNewStackTrace ? (
            <IssueStackTrace
              initialCollapse={initialCollapse}
              event={event}
              stacktrace={stacktrace.data}
              projectSlug={projectSlug}
              group={group}
            />
          ) : (
            <StackTrace
              initialCollapse={initialCollapse}
              event={event}
              data={stacktrace.data}
              projectSlug={projectSlug}
              groupingCurrentLevel={groupingCurrentLevel}
            />
          )}
        </EntryErrorBoundary>
      )}
      {defined(threads) && (
        <EntryErrorBoundary type={EntryType.THREADS}>
          {shouldUseNewNativeThreadStackTrace ? (
            <IssueThreadStackTrace
              initialCollapse={initialCollapse}
              event={event}
              data={threads.data}
              projectSlug={projectSlug}
              groupingCurrentLevel={groupingCurrentLevel}
              group={group}
            />
          ) : (
            <Threads
              initialCollapse={initialCollapse}
              event={event}
              data={threads.data}
              projectSlug={projectSlug}
              groupingCurrentLevel={groupingCurrentLevel}
              group={group}
            />
          )}
        </EntryErrorBoundary>
      )}
    </Fragment>
  );
}
