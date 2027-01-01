import {createSerializer} from 'nuqs';

import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Heading} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {getEventStackTraceSectionKey} from 'sentry/components/events/eventStackTrace';
import {ExceptionDescription} from 'sentry/components/stackTrace/exceptionHeader';
import {
  getStackTracePreviewData,
  IssueStackTracePreview,
} from 'sentry/components/stackTrace/issueStackTrace/issueStackTracePreview';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import {getMessage} from 'sentry/utils/events';
import {useLocation} from 'sentry/utils/useLocation';

import {inboxIssueTabParser} from './utils';

const serializeInboxIssueTab = createSerializer({preview: inboxIssueTabParser});

export function InboxIssueStackTrace({event, group}: {event: Event; group: Group}) {
  const location = useLocation();
  const preview = getStackTracePreviewData(event);
  if (!preview) {
    return null;
  }

  const {exception, stacktrace} = preview;
  const previewStacktrace = {
    ...stacktrace,
    frames: stacktrace.frames?.map(frame =>
      frame.vars ? {...frame, vars: null} : frame
    ),
  };
  const errorType = exception?.type || event.metadata.type || group.metadata.type;
  const errorMessage =
    exception?.value || event.metadata.value || event.message || getMessage(group);
  const stackTraceSection = getEventStackTraceSectionKey(event, group);

  return (
    <Stack as="section" aria-label={t('Stack Trace')} gap="md">
      <Flex justify="between" align="baseline" gap="md" wrap="wrap">
        <Tooltip title={t('from %s', exception?.module)} disabled={!exception?.module}>
          <Heading as="h3" size="md" wordBreak="break-word">
            {errorType || t('Stack Trace')}
          </Heading>
        </Tooltip>
        {stackTraceSection && (
          <Link
            to={{
              pathname: location.pathname,
              search: serializeInboxIssueTab(location.search, {preview: 'telemetry'}),
              hash: `#${stackTraceSection}`,
            }}
          >
            {t('View full stack trace')}
          </Link>
        )}
      </Flex>
      {errorMessage && <ExceptionDescription value={errorMessage} mechanism={null} />}
      <Container borderColor="primary" radius="md" overflow="hidden">
        <ErrorBoundary mini>
          <IssueStackTracePreview
            key={event.id}
            collapseAll={false}
            event={event}
            stacktrace={previewStacktrace}
            groupingCurrentLevel={group.metadata.current_level}
            maxDepth={3}
          />
        </ErrorBoundary>
      </Container>
    </Stack>
  );
}
