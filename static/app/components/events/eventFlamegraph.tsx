import {lazy} from 'react';
import {useQuery} from '@tanstack/react-query';

import {LazyLoad} from 'sentry/components/lazyLoad';
import type {Event} from 'sentry/types/event';
import type {IssueAttachment} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';

// Few events carry a flamegraph, so the section waits for the attachment list.
const LazyEventFlamegraphSection = lazy(() =>
  import('./eventFlamegraphSection').then(module => ({
    default: module.EventFlamegraphSection,
  }))
);

type Props = {event: Event; project: Project};

function EventFlamegraphContent({event, project}: Props) {
  const organization = useOrganization();
  const attachmentsQuery = useQuery({
    ...apiOptions.as<IssueAttachment[]>()(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/events/$eventId/attachments/',
      {
        path: {
          organizationIdOrSlug: organization.slug,
          projectIdOrSlug: project.slug,
          eventId: event.id,
        },
        staleTime: Infinity,
      }
    ),
    retry: false,
  });
  const [first, ...rest] =
    attachmentsQuery.data?.filter(attachment => attachment.type === 'event.flamegraph') ??
    [];

  if (!first) {
    return null;
  }

  return (
    <LazyLoad
      LazyComponent={LazyEventFlamegraphSection}
      attachments={[first, ...rest]}
      project={project}
      loadingFallback={null}
    />
  );
}

export function EventFlamegraph(props: Props) {
  const organization = useOrganization();
  if (
    !organization.features.includes('event-attachments') ||
    !organization.features.includes('flamegraph-attachments')
  ) {
    return null;
  }
  return <EventFlamegraphContent key={props.event.id} {...props} />;
}
