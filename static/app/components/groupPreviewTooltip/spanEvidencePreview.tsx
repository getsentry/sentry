import {lazy, useEffect} from 'react';
import styled from '@emotion/styled';

import {LazyLoad} from 'sentry/components/lazyLoad';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {KeyValueTableCardPanel} from 'sentry/components/tables/keyValueTable';
import {t} from 'sentry/locale';
import type {EventTransaction} from 'sentry/types/event';

import {GroupPreviewHovercard} from './groupPreviewHovercard';
import {useDelayedLoadingState, usePreviewEvent} from './utils';

const LazySpanEvidenceKeyValueList = lazy(() =>
  import('sentry/components/events/interfaces/performance/spanEvidenceKeyValueList').then(
    m => ({default: m.SpanEvidenceKeyValueList})
  )
);

type SpanEvidencePreviewProps = {
  children: React.ReactNode;
  groupId: string;
  query?: string;
};

type SpanEvidencePreviewBodyProps = {
  groupId: string;
  onRequestBegin: () => void;
  onRequestEnd: () => void;
  onUnmount: () => void;
  query?: string;
};

function SpanEvidencePreviewBody({
  groupId,
  onRequestBegin,
  onRequestEnd,
  onUnmount,
  query,
}: SpanEvidencePreviewBodyProps) {
  const {data, isPending, isError} = usePreviewEvent<EventTransaction>({groupId, query});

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
      <EmptyWrapper>
        <LoadingIndicator size={32} />
      </EmptyWrapper>
    );
  }

  if (isError) {
    return <EmptyWrapper>{t('Failed to load preview')}</EmptyWrapper>;
  }

  if (data) {
    return (
      <PreviewBody data-test-id="span-evidence-preview-body">
        <LazyLoad
          LazyComponent={LazySpanEvidenceKeyValueList}
          loadingFallback={
            <EmptyWrapper>
              <LoadingIndicator size={32} />
            </EmptyWrapper>
          }
          event={data}
        />
      </PreviewBody>
    );
  }

  return (
    <EmptyWrapper>
      {t('There is no span evidence available for this issue.')}
    </EmptyWrapper>
  );
}

export function SpanEvidencePreview({
  children,
  groupId,
  query,
}: SpanEvidencePreviewProps) {
  const {shouldShowLoadingState, onRequestBegin, onRequestEnd, reset} =
    useDelayedLoadingState();

  return (
    <GroupPreviewHovercard
      hide={!shouldShowLoadingState}
      body={
        <SpanEvidencePreviewBody
          onRequestBegin={onRequestBegin}
          onRequestEnd={onRequestEnd}
          onUnmount={reset}
          groupId={groupId}
          query={query}
        />
      }
    >
      {children}
    </GroupPreviewHovercard>
  );
}

const PreviewBody = styled('div')`
  width: 700px;

  > ${KeyValueTableCardPanel} {
    border: none;
    margin: 0;
  }
`;

const EmptyWrapper = styled('div')`
  color: ${p => p.theme.tokens.content.secondary};
  padding: ${p => p.theme.space.lg};
  font-size: ${p => p.theme.font.size.md};
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 56px;
`;
