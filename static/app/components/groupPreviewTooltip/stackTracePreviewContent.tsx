import {useMemo} from 'react';

import {Container} from '@sentry/scraps/layout';

import {
  getStackTracePreviewData,
  IssueStackTracePreview,
} from 'sentry/components/stackTrace/issueStackTrace/issueStackTracePreview';
import type {Event} from 'sentry/types/event';

interface StackTracePreviewContentProps {
  emptyMessage: React.ReactNode;
  event: Event;
  groupingCurrentLevel?: number;
}

export function StackTracePreviewContent({
  emptyMessage,
  event,
  groupingCurrentLevel,
}: StackTracePreviewContentProps) {
  const stacktrace = useMemo(() => getStackTracePreviewData(event)?.stacktrace, [event]);

  if (!stacktrace) {
    return emptyMessage;
  }

  return (
    <Container width="700px">
      <IssueStackTracePreview
        event={event}
        stacktrace={stacktrace}
        groupingCurrentLevel={groupingCurrentLevel}
      />
    </Container>
  );
}
