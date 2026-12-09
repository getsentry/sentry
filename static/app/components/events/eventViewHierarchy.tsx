import {lazy} from 'react';

import {useFetchEventAttachments} from 'sentry/actionCreators/events';
import {LazyLoad} from 'sentry/components/lazyLoad';
import type {Event} from 'sentry/types/event';
import type {Project} from 'sentry/types/project';
import {useOrganization} from 'sentry/utils/useOrganization';

// Few events carry a view hierarchy, so the section waits for the attachment list.
const LazyEventViewHierarchySection = lazy(() =>
  import('./eventViewHierarchySection').then(module => ({
    default: module.EventViewHierarchySection,
  }))
);

type Props = {event: Event; project: Project; disableCollapsePersistence?: boolean};

function EventViewHierarchyContent({event, project, disableCollapsePersistence}: Props) {
  const organization = useOrganization();

  const {data: attachments} = useFetchEventAttachments(
    {orgSlug: organization.slug, projectSlug: project.slug, eventId: event.id},
    {notifyOnChangeProps: ['data']}
  );
  const hierarchyMeta = attachments?.find(
    attachment => attachment.type === 'event.view_hierarchy'
  );

  if (!hierarchyMeta) {
    return null;
  }

  return (
    <LazyLoad
      LazyComponent={LazyEventViewHierarchySection}
      event={event}
      project={project}
      hierarchyMeta={hierarchyMeta}
      disableCollapsePersistence={disableCollapsePersistence}
      loadingFallback={null}
    />
  );
}

export function EventViewHierarchy(props: Props) {
  const organization = useOrganization();

  if (!organization.features.includes('event-attachments')) {
    return null;
  }

  return <EventViewHierarchyContent {...props} />;
}
