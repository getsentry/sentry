import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from 'react';
import type {ReactNode} from 'react';

import {findBestThread} from 'sentry/components/events/interfaces/threads/threadSelector/findBestThread';
import {StackTraceDisplayOptionsProvider} from 'sentry/components/stackTrace/displayOptionsContext';
import type {Event, Thread} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {defined} from 'sentry/utils/defined';
import {useDetailedProject} from 'sentry/utils/project/useDetailedProject';
import {useOrganization} from 'sentry/utils/useOrganization';
import {setActiveThreadId as setCopyIssueDetailsActiveThreadId} from 'sentry/views/issueDetails/hooks/useCopyIssueDetails';

import {
  getActiveThreadStackTraceModel,
  type ActiveThreadStackTraceModel,
} from './activeThreadModel';

interface IssueThreadStackTraceContextValue {
  activeThreadModel: ActiveThreadStackTraceModel;
  changeThread: (direction: 'previous' | 'next') => void;
  event: Event;
  group: Group | undefined;
  groupingCurrentLevel: Group['metadata']['current_level'] | undefined;
  hasScmSourceContext: boolean;
  isShared: boolean;
  projectSlug: Project['slug'] | undefined;
  setActiveThread: (thread: Thread | undefined) => void;
  threads: Thread[];
}

interface IssueThreadStackTraceProvidersProps {
  children: ReactNode;
  event: Event;
  group: Group | undefined;
  isShared: boolean;
  projectSlug: Project['slug'] | undefined;
  threads: Thread[];
}

const IssueThreadStackTraceContext =
  createContext<IssueThreadStackTraceContextValue | null>(null);

export function useIssueThreadStackTraceContext() {
  const context = useContext(IssueThreadStackTraceContext);
  if (!context) {
    throw new Error(
      'useIssueThreadStackTraceContext must be used within IssueThreadStackTrace'
    );
  }
  return context;
}

export function useActiveThread() {
  return useIssueThreadStackTraceContext().activeThreadModel.activeThread;
}

export function IssueThreadStackTraceProviders({
  children,
  event,
  group,
  isShared,
  projectSlug,
  threads,
}: IssueThreadStackTraceProvidersProps) {
  const organization = useOrganization();
  const groupingCurrentLevel = group?.metadata.current_level;
  const storageKey = projectSlug
    ? `issue-details-stracktrace-display-${organization.slug}-${projectSlug}`
    : undefined;
  const {data: detailedProject} = useDetailedProject(
    {orgSlug: organization.slug, projectSlug: projectSlug ?? ''},
    {enabled: defined(projectSlug)}
  );
  const hasScmSourceContext = !!detailedProject?.scmSourceContextEnabled;
  const [selectedThreadId, setSelectedThreadId] = useState(
    () => findBestThread(threads)?.id
  );
  const activeThread = useMemo(
    () =>
      threads.find(thread => thread.id === selectedThreadId) ?? findBestThread(threads),
    [selectedThreadId, threads]
  );
  const activeThreadModel = useMemo(
    () => getActiveThreadStackTraceModel({activeThread, event}),
    [activeThread, event]
  );
  const setActiveThread = useCallback((thread: Thread | undefined) => {
    setSelectedThreadId(thread?.id);
  }, []);

  const changeThread = useCallback(
    (direction: 'previous' | 'next') => {
      const index = threads.findIndex(thread => thread.id === activeThread?.id);
      // `at` wraps negative indexes, the modulo wraps past the end.
      const nextIndex = (index + (direction === 'next' ? 1 : -1)) % threads.length;
      setSelectedThreadId(threads.at(nextIndex)?.id);
    },
    [activeThread, threads]
  );

  useEffect(() => {
    setCopyIssueDetailsActiveThreadId(activeThreadModel.activeThread?.id);
  }, [activeThreadModel.activeThread?.id]);

  const contextValue = useMemo<IssueThreadStackTraceContextValue>(
    () => ({
      activeThreadModel,
      changeThread,
      event,
      group,
      groupingCurrentLevel,
      hasScmSourceContext,
      isShared,
      projectSlug,
      setActiveThread,
      threads,
    }),
    [
      activeThreadModel,
      changeThread,
      event,
      group,
      groupingCurrentLevel,
      hasScmSourceContext,
      isShared,
      projectSlug,
      setActiveThread,
      threads,
    ]
  );

  return (
    <IssueThreadStackTraceContext value={contextValue}>
      <StackTraceDisplayOptionsProvider
        platform={activeThreadModel.platform}
        hasMinifiedStacktrace={activeThreadModel.hasMinifiedStacktrace}
        forceFullView={activeThreadModel.forceFullView}
        defaultIsNewestFirst={activeThreadModel.defaultIsNewestFirst}
        storageKey={storageKey}
      >
        {children}
      </StackTraceDisplayOptionsProvider>
    </IssueThreadStackTraceContext>
  );
}
