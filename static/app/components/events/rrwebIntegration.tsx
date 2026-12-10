import {lazy} from 'react';
import {useQuery} from '@tanstack/react-query';

import {FoldSection} from 'sentry/components/foldSection/foldSection';
import {SectionKey} from 'sentry/components/foldSection/sectionKey';
import {LazyLoad} from 'sentry/components/lazyLoad';
import {LoadingError} from 'sentry/components/loadingError';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {IssueAttachment} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {resolveHostname} from 'sentry/utils/api/resolveHostname';
import {useOrganization} from 'sentry/utils/useOrganization';

type Props = {
  event: Event;
  orgId: Organization['id'];
  projectSlug: Project['slug'];
  disableCollapsePersistence?: boolean;
};

const LazyReplayer = lazy(() => import('./rrwebReplayer'));

function EventRRWebIntegrationContent({
  orgId,
  projectSlug,
  event,
  disableCollapsePersistence,
}: Props) {
  const {
    data: attachmentList,
    isPending,
    isError,
    refetch,
  } = useQuery(
    apiOptions.as<IssueAttachment[]>()(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/events/$eventId/attachments/',
      {
        path: {
          organizationIdOrSlug: orgId,
          projectIdOrSlug: projectSlug,
          eventId: event.id,
        },
        // This was changed from `rrweb.json`, so that we can instead
        // support incremental rrweb events as attachments. This is to avoid
        // having clients uploading a single, large sized replay.
        //
        // Note: This will include all attachments that contain `rrweb`
        // anywhere its name. We need to maintain compatibility with existing
        // rrweb plugin users (single replay), but also support incremental
        // replays as well. I can't think of a reason why someone would have
        // a non-rrweb replay containing the string `rrweb`, but people have
        // surprised me before.
        query: {query: 'rrweb'},
        staleTime: 0,
      }
    )
  );

  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }

  if (isPending) {
    // hide loading indicator
    return null;
  }

  if (!attachmentList?.length) {
    return null;
  }

  const createAttachmentUrl = (attachment: IssueAttachment) =>
    resolveHostname(
      `/api/0/projects/${orgId}/${projectSlug}/events/${event.id}/attachments/${attachment.id}/?download`
    );

  return (
    <FoldSection
      sectionKey={SectionKey.RRWEB}
      title={t('Replay')}
      disableCollapsePersistence={disableCollapsePersistence}
    >
      <LazyLoad
        LazyComponent={LazyReplayer}
        urls={attachmentList.map(createAttachmentUrl)}
      />
    </FoldSection>
  );
}

export function EventRRWebIntegration(props: Props) {
  const organization = useOrganization();
  const hasReplay = Boolean(
    props.event?.tags?.find(({key}) => key === 'replayId')?.value
  );
  const hasEventAttachmentsFeature = organization.features.includes('event-attachments');

  if (hasReplay || !hasEventAttachmentsFeature) {
    return null;
  }

  return <EventRRWebIntegrationContent {...props} />;
}
