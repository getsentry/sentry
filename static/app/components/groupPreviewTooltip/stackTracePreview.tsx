import {useEffect, useMemo} from 'react';

import {Container, Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {isStacktraceNewestFirst} from 'sentry/components/events/interfaces/utils';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {IssueStackTracePreview} from 'sentry/components/stackTrace/issueStackTrace/issueStackTracePreview';
import {findBestThread} from 'sentry/components/stackTrace/issueThreadStackTrace/threadSelector/findBestThread';
import {getThreadStacktrace} from 'sentry/components/stackTrace/issueThreadStackTrace/threadSelector/getThreadStacktrace';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import {EntryType} from 'sentry/types/event';
import type {StacktraceType} from 'sentry/types/stacktrace';
import {defined} from 'sentry/utils/defined';

import {GroupPreviewHovercard} from './groupPreviewHovercard';
import {useDelayedLoadingState, usePreviewEvent} from './utils';

export function getStacktrace(event: Event): StacktraceType | null {
  const exceptionsWithStacktrace =
    event.entries
      .find(e => e.type === EntryType.EXCEPTION)
      ?.data?.values.filter(({stacktrace}: any) => defined(stacktrace)) ?? [];

  const exceptionStacktrace: StacktraceType | undefined = isStacktraceNewestFirst()
    ? exceptionsWithStacktrace[exceptionsWithStacktrace.length - 1]?.stacktrace
    : exceptionsWithStacktrace[0]?.stacktrace;

  if (exceptionStacktrace) {
    return exceptionStacktrace;
  }

  const threads =
    event.entries.find(e => e.type === EntryType.THREADS)?.data?.values ?? [];
  const bestThread = findBestThread(threads);

  if (!bestThread) {
    return null;
  }

  const bestThreadStacktrace = getThreadStacktrace(false, bestThread);

  if (bestThreadStacktrace) {
    return bestThreadStacktrace;
  }

  return null;
}

type StackTracePreviewProps = {
  children: React.ReactNode;
  groupId: string;
  groupingCurrentLevel?: number;
  query?: string;
};

interface StackTracePreviewBodyProps extends Pick<
  StackTracePreviewProps,
  'groupId' | 'groupingCurrentLevel' | 'query'
> {
  onRequestBegin: () => void;
  onRequestEnd: () => void;
  onUnmount: () => void;
}

function StackTracePreviewBody({
  groupId,
  groupingCurrentLevel,
  onRequestBegin,
  onRequestEnd,
  onUnmount,
  query,
}: StackTracePreviewBodyProps) {
  const {data, isPending, isError} = usePreviewEvent({groupId, query});

  useEffect(() => {
    if (isPending) {
      onRequestBegin();
    } else {
      onRequestEnd();
    }

    return onUnmount;
  }, [isPending, onRequestBegin, onRequestEnd, onUnmount]);

  const stacktrace = useMemo(() => (data ? getStacktrace(data) : null), [data]);

  if (isPending) {
    return (
      <NoStackTraceMessage>
        <LoadingIndicator size={32} />
      </NoStackTraceMessage>
    );
  }

  if (isError) {
    return <NoStackTraceMessage>{t('Failed to load stack trace.')}</NoStackTraceMessage>;
  }

  if (stacktrace && data) {
    return (
      <Container width="700px">
        <IssueStackTracePreview
          event={data}
          stacktrace={stacktrace}
          groupingCurrentLevel={groupingCurrentLevel}
        />
      </Container>
    );
  }

  return (
    <NoStackTraceMessage>
      {t('There is no stack trace available for this issue.')}
    </NoStackTraceMessage>
  );
}

function StackTracePreview({children, ...props}: StackTracePreviewProps) {
  const {shouldShowLoadingState, onRequestBegin, onRequestEnd, reset} =
    useDelayedLoadingState();

  return (
    <span data-testid="stacktrace-preview">
      <GroupPreviewHovercard
        hide={!shouldShowLoadingState}
        body={
          <StackTracePreviewBody
            onRequestBegin={onRequestBegin}
            onRequestEnd={onRequestEnd}
            onUnmount={reset}
            {...props}
          />
        }
      >
        {children}
      </GroupPreviewHovercard>
    </span>
  );
}

export {StackTracePreview};

function NoStackTraceMessage({children}: {children: React.ReactNode}) {
  return (
    <Flex align="center" justify="center" padding="lg" minHeight="56px">
      <Text as="div" size="md" variant="muted">
        {children}
      </Text>
    </Flex>
  );
}
