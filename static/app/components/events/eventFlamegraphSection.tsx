import {lazy, useMemo, useState} from 'react';
import {useQuery} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {Container, Stack} from '@sentry/scraps/layout';
import {Select} from '@sentry/scraps/select';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {LazyLoad} from 'sentry/components/lazyLoad';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import type {IssueAttachment} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SectionKey} from 'sentry/views/issueDetails/context';
import {FoldSection} from 'sentry/views/issueDetails/foldSection';

import {parseFlamegraphAttachment} from './flamegraphAttachment/utils';

// The renderer only loads once the attachment has been fetched
const FlamegraphAttachment = lazy(() =>
  import('./flamegraphAttachment').then(module => ({
    default: module.FlamegraphAttachment,
  }))
);

interface EventFlamegraphSectionProps {
  /** The event's flamegraph attachments, never empty. */
  attachments: [IssueAttachment, ...IssueAttachment[]];
  project: Project;
}

export function EventFlamegraphSection({
  attachments,
  project,
}: EventFlamegraphSectionProps) {
  const organization = useOrganization();
  const [selectedAttachment, setSelectedAttachment] = useState<string>();
  const attachment =
    attachments.find(item => item.id === selectedAttachment) ?? attachments[0];
  const attachmentQuery = useQuery({
    ...apiOptions.as<unknown>()(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/events/$eventId/attachments/$attachmentId/',
      {
        path: {
          organizationIdOrSlug: organization.slug,
          projectIdOrSlug: project.slug,
          eventId: attachment.event_id,
          attachmentId: attachment.id,
        },
        headers: {Accept: '*/*; charset=utf-8'},
        query: {download: true},
        staleTime: Infinity,
      }
    ),
    retry: false,
  });
  const parsed = useMemo(() => {
    if (attachmentQuery.isPending || attachmentQuery.isError) {
      return null;
    }
    try {
      return {data: parseFlamegraphAttachment(attachmentQuery.data)};
    } catch (error) {
      return {
        error:
          error instanceof Error
            ? error.message
            : t('Failed to read flamegraph attachment.'),
      };
    }
  }, [attachmentQuery.data, attachmentQuery.isPending, attachmentQuery.isError]);

  return (
    <FoldSection sectionKey={SectionKey.FLAMEGRAPH_ATTACHMENT} title={t('Flamegraph')}>
      <Stack gap="md">
        {attachments.length > 1 && (
          <Container maxWidth="400px">
            <Select
              aria-label={t('Flamegraph attachment')}
              value={attachment.id}
              options={attachments.map(item => ({value: item.id, label: item.name}))}
              onChange={option => setSelectedAttachment(option.value)}
              clearable={false}
            />
          </Container>
        )}
        {attachmentQuery.isPending ? (
          <LoadingIndicator />
        ) : attachmentQuery.isError ? (
          <LoadingError
            message={getRequestErrorUserMessage(
              attachmentQuery.error,
              t('Failed to load flamegraph attachment.')
            )}
            onRetry={attachmentQuery.refetch}
          />
        ) : parsed && 'error' in parsed ? (
          <Alert variant="warning">{parsed.error}</Alert>
        ) : parsed && 'data' in parsed ? (
          <ErrorBoundary mini>
            <LazyLoad
              key={attachment.id}
              LazyComponent={FlamegraphAttachment}
              data={parsed.data}
            />
          </ErrorBoundary>
        ) : null}
      </Stack>
    </FoldSection>
  );
}
