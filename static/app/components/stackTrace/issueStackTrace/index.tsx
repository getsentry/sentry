import {useMemo} from 'react';

import {Stack} from '@sentry/scraps/layout';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {
  getStacktracePlatform,
  isStacktraceNewestFirst,
} from 'sentry/components/events/interfaces/utils';
import {SuspectCommits} from 'sentry/components/events/suspectCommits';
import {StackTraceDisplayOptionsProvider} from 'sentry/components/stackTrace/displayOptionsContext';
import {supportsAppleCrashReport} from 'sentry/components/stackTrace/native/appleCrashReport';
import {NativeAppleCrashReportContent} from 'sentry/components/stackTrace/native/nativeAppleCrashReportContent';
import {useStackTraceViewState} from 'sentry/components/stackTrace/stackTraceContext';
import {t} from 'sentry/locale';
import type {Event, ExceptionValue} from 'sentry/types/event';
import {EntryType} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import type {StacktraceType} from 'sentry/types/stacktrace';
import {defined} from 'sentry/utils/defined';
import {isNativePlatform} from 'sentry/utils/platform';
import {useDetailedProject} from 'sentry/utils/project/useDetailedProject';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SectionKey} from 'sentry/views/issueDetails/context';
import {FoldSection} from 'sentry/views/issueDetails/foldSection';

import {IssueExceptionStackTrace} from './exceptionStackTrace';
import {IssueStackTraceActions} from './issueStackTraceActions';
import {formatExceptionsAsText, getOrderedExceptions} from './utils';

interface IssueStackTraceBaseProps {
  event: Event;
  group?: Group;
  groupingCurrentLevel?: Group['metadata']['current_level'];
  /** Use a local initial section state instead of saved collapse preferences. */
  initialCollapse?: boolean;
  /**
   * Public shared issue page. Renders only from event data, without frame
   * actions, banners, or anything else that needs an authenticated request.
   */
  isShared?: boolean;
  projectSlug?: Project['slug'];
}

/** Exception stack traces with chaining, type/value metadata, and minified variants. */
interface ExceptionStackTraceProps extends IssueStackTraceBaseProps {
  values: ExceptionValue[];
  stacktrace?: never;
}

/** Bare stack trace with no exception metadata (e.g. log/message events). */
interface StandaloneStackTraceProps extends IssueStackTraceBaseProps {
  stacktrace: StacktraceType;
  values?: never;
}

type IssueStackTraceProps = ExceptionStackTraceProps | StandaloneStackTraceProps;

export function IssueStackTrace(props: IssueStackTraceProps) {
  const {event, group, projectSlug, initialCollapse, isShared} = props;
  const groupingCurrentLevel =
    props.groupingCurrentLevel ?? group?.metadata.current_level;
  const organization = useOrganization();
  const storageKey = projectSlug
    ? `issue-details-stracktrace-display-${organization.slug}-${projectSlug}`
    : undefined;

  const eventHasThreads = event.entries?.some(entry => entry.type === EntryType.THREADS);
  if (eventHasThreads) {
    return null;
  }

  const isStandalone = 'stacktrace' in props && !!props.stacktrace;

  let values: ExceptionValue[];
  if (isStandalone) {
    if (!(props.stacktrace.frames ?? []).length) {
      return null;
    }
    values = [
      {
        stacktrace: props.stacktrace,
        type: '',
        value: null,
        module: null,
        mechanism: null,
        threadId: null,
        rawStacktrace: null,
      },
    ];
  } else {
    values = props.values;
  }

  const hasMinifiedStacktrace =
    !isStandalone && values.some(v => v.rawStacktrace !== null);

  const platform = getStacktracePlatform(
    event,
    values.find(value => value.stacktrace)?.stacktrace
  );
  const isNative =
    isNativePlatform(platform) ||
    values.some(value =>
      isNativePlatform(getStacktracePlatform(event, value.stacktrace))
    );

  return (
    <StackTraceDisplayOptionsProvider
      // Reset display and frame state when switching events
      key={event.id}
      platform={platform}
      storageKey={storageKey}
      defaultIsNewestFirst={isStacktraceNewestFirst()}
      hasMinifiedStacktrace={hasMinifiedStacktrace}
      // Traces without both app and system frames only have the full view.
      forceFullView={isNative && !values.some(value => value.stacktrace?.hasSystemFrames)}
    >
      <IssueStackTraceContent
        initialCollapse={initialCollapse}
        event={event}
        values={values}
        group={group}
        groupingCurrentLevel={groupingCurrentLevel}
        projectSlug={projectSlug}
        isStandalone={isStandalone}
        isNative={isNative}
        isShared={isShared}
      />
    </StackTraceDisplayOptionsProvider>
  );
}

function IssueStackTraceContent({
  initialCollapse,
  event,
  values,
  group,
  projectSlug,
  isStandalone,
  isNative,
  isShared,
  groupingCurrentLevel,
}: IssueStackTraceBaseProps & {
  isNative: boolean;
  isStandalone: boolean;
  values: ExceptionValue[];
}) {
  const {isMinified, isNewestFirst, view} = useStackTraceViewState();
  const organization = useOrganization();
  const {data: detailedProject} = useDetailedProject(
    {orgSlug: organization.slug, projectSlug: projectSlug ?? ''},
    {enabled: defined(projectSlug)}
  );
  const hasScmSourceContext = !!detailedProject?.scmSourceContextEnabled;
  const exceptions = useMemo(
    () => getOrderedExceptions(values, isNewestFirst, view),
    [values, isNewestFirst, view]
  );

  if (exceptions.length === 0) {
    return null;
  }

  const sectionKey = isStandalone ? SectionKey.STACKTRACE : SectionKey.EXCEPTION;
  const showAppleCrashReport =
    view === 'raw' &&
    isNative &&
    !isStandalone &&
    !!projectSlug &&
    supportsAppleCrashReport(event.platform);

  return (
    <FoldSection
      sectionKey={sectionKey}
      title="Stack Trace"
      actions={
        <IssueStackTraceActions
          copyText={() =>
            formatExceptionsAsText({
              exceptions,
              platform: event.platform,
              isMinified,
              isStandalone,
            })
          }
          event={event}
          frames={values.flatMap(
            value =>
              (isMinified ? (value.rawStacktrace ?? value.stacktrace) : value.stacktrace)
                ?.frames ?? []
          )}
          isNative={isNative}
          projectSlug={projectSlug}
        />
      }
      initialCollapse={initialCollapse}
      disableCollapsePersistence={initialCollapse !== undefined}
    >
      <Stack gap="lg">
        {showAppleCrashReport ? (
          <NativeAppleCrashReportContent eventId={event.id} projectSlug={projectSlug} />
        ) : (
          <IssueExceptionStackTrace
            groupingCurrentLevel={groupingCurrentLevel}
            event={event}
            hasScmSourceContext={hasScmSourceContext}
            isShared={isShared}
            isStandalone={isStandalone}
            values={values}
          />
        )}
        <IssueStackTraceSuspectCommits
          event={event}
          group={group}
          projectSlug={projectSlug}
        />
      </Stack>
    </FoldSection>
  );
}

function IssueStackTraceSuspectCommits({
  event,
  group,
  projectSlug,
}: IssueStackTraceBaseProps) {
  if (!group || !projectSlug) {
    return null;
  }

  return (
    <ErrorBoundary mini message={t('There was an error loading suspect commits')}>
      <SuspectCommits projectSlug={projectSlug} eventId={event.id} group={group} />
    </ErrorBoundary>
  );
}
