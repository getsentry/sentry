import {useMemo} from 'react';

import {Stack} from '@sentry/scraps/layout';

import {t, tn} from 'sentry/locale';
import type {EntryThreads, Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {SectionKey} from 'sentry/views/issueDetails/context';
import {FoldSection} from 'sentry/views/issueDetails/foldSection';

import {IssueThreadStackTraceActions} from './actions';
import {
  ActiveThreadStackTrace,
  IssueThreadStackTraceSuspectCommits,
} from './activeThreadStackTrace';
import {IssueThreadStackTraceProviders} from './context';
import {ThreadSummary} from './threadSummary';

type Props = {
  data: EntryThreads['data'];
  event: Event;
  group?: Group;
  /** Use a local initial section state instead of saved collapse preferences. */
  initialCollapse?: boolean;
  /**
   * Public shared issue page. Renders only from event data, without frame
   * actions, banners, or anything else that needs an authenticated request.
   */
  isShared?: boolean;
  projectSlug?: Project['slug'];
};

export function IssueThreadStackTrace({
  initialCollapse,
  data,
  event,
  projectSlug,
  group,
  isShared = false,
}: Props) {
  const threads = useMemo(
    () => (data.values ?? []).toSorted((a, b) => Number(b.crashed) - Number(a.crashed)),
    [data.values]
  );
  const hasMoreThanOneThread = threads.length > 1;

  return (
    <IssueThreadStackTraceProviders
      key={event.id}
      event={event}
      group={group}
      isShared={isShared}
      projectSlug={projectSlug}
      threads={threads}
    >
      <FoldSection
        // Same keys as the legacy Threads section so anchors and Jump To links keep working.
        sectionKey={hasMoreThanOneThread ? SectionKey.STACKTRACE : SectionKey.THREADS}
        title={
          hasMoreThanOneThread
            ? tn('Stack Trace', 'Stack Traces', threads.length)
            : t('Stack Trace')
        }
        actions={<IssueThreadStackTraceActions />}
        initialCollapse={initialCollapse}
        disableCollapsePersistence
      >
        <Stack gap="lg">
          <ThreadSummary />
          <ActiveThreadStackTrace />
          <IssueThreadStackTraceSuspectCommits />
        </Stack>
      </FoldSection>
    </IssueThreadStackTraceProviders>
  );
}
