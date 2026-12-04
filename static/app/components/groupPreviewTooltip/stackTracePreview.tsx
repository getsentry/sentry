import {useEffect, useMemo} from 'react';
import styled from '@emotion/styled';

import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {
  getStackTracePreviewData,
  IssueStackTracePreview,
} from 'sentry/components/stackTrace/issueStackTrace/issueStackTracePreview';
import {t} from 'sentry/locale';

import {GroupPreviewHovercard} from './groupPreviewHovercard';
import {useDelayedLoadingState, usePreviewEvent} from './utils';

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

  const stacktrace = useMemo(
    () => (data ? getStackTracePreviewData(data)?.stacktrace : null),
    [data]
  );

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
      <StackTracePreviewWrapper>
        <IssueStackTracePreview
          event={data}
          stacktrace={stacktrace}
          groupingCurrentLevel={groupingCurrentLevel}
        />
      </StackTracePreviewWrapper>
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

const StackTracePreviewWrapper = styled('div')`
  width: 700px;

  .traceback {
    margin-bottom: 0;
    border: 0;
  }
`;

function NoStackTraceMessage({children}: {children: React.ReactNode}) {
  return (
    <Flex align="center" justify="center" padding="lg" minHeight="56px">
      <Text as="div" size="md" variant="muted">
        {children}
      </Text>
    </Flex>
  );
}
