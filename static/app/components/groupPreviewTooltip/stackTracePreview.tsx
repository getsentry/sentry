import {lazy, useEffect} from 'react';

import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {LazyLoad} from 'sentry/components/lazyLoad';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';

import {GroupPreviewHovercard} from './groupPreviewHovercard';
import {useDelayedLoadingState, usePreviewEvent} from './utils';

const LazyStackTracePreviewContent = lazy(() =>
  import('./stackTracePreviewContent').then(m => ({default: m.StackTracePreviewContent}))
);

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

  const emptyMessage = (
    <NoStackTraceMessage>
      {t('There is no stack trace available for this issue.')}
    </NoStackTraceMessage>
  );

  if (!data) {
    return emptyMessage;
  }

  return (
    <LazyLoad
      LazyComponent={LazyStackTracePreviewContent}
      loadingFallback={
        <NoStackTraceMessage>
          <LoadingIndicator size={32} />
        </NoStackTraceMessage>
      }
      event={data}
      groupingCurrentLevel={groupingCurrentLevel}
      emptyMessage={emptyMessage}
    />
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
