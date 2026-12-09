import {lazy, useMemo} from 'react';
import * as Sentry from '@sentry/react';
import {useQuery} from '@tanstack/react-query';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {LazyLoad} from 'sentry/components/lazyLoad';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {IssueAttachment} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SectionKey} from 'sentry/views/issueDetails/context';
import {FoldSection} from 'sentry/views/issueDetails/foldSection';

import {getPlatform, getPlatformViewConfig} from './viewHierarchy/utils';
import type {ViewHierarchyData} from './viewHierarchy';

// The renderer only loads once the attachment has been fetched
const ViewHierarchy = lazy(() =>
  import('./viewHierarchy').then(module => ({default: module.ViewHierarchy}))
);

interface EventViewHierarchySectionProps {
  event: Event;
  hierarchyMeta: IssueAttachment;
  project: Project;
  disableCollapsePersistence?: boolean;
}

export function EventViewHierarchySection({
  event,
  project,
  hierarchyMeta,
  disableCollapsePersistence,
}: EventViewHierarchySectionProps) {
  const organization = useOrganization();

  // There should be only one view hierarchy.
  const hierarchyQuery = useQuery({
    ...apiOptions.as<string | ViewHierarchyData>()(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/events/$eventId/attachments/$attachmentId/',
      {
        path: {
          organizationIdOrSlug: organization.slug,
          projectIdOrSlug: project.slug,
          eventId: hierarchyMeta.event_id,
          attachmentId: hierarchyMeta.id,
        },
        headers: {Accept: '*/*; charset=utf-8'},
        query: {download: true},
        staleTime: Infinity,
      }
    ),
    retry: false,
  });

  // Memoize the JSON parsing because downstream hooks depend on
  // referential equality of objects in the data
  const hierarchy = useMemo(() => {
    if (!hierarchyQuery.data) {
      return null;
    }

    if (typeof hierarchyQuery.data !== 'string') {
      return hierarchyQuery.data;
    }

    try {
      return JSON.parse(hierarchyQuery.data) as ViewHierarchyData;
    } catch (err) {
      Sentry.captureException(err);
      return null;
    }
  }, [hierarchyQuery.data]);

  const platform = getPlatform({event, project});
  const platformViewConfig = getPlatformViewConfig(platform);

  return (
    <FoldSection
      sectionKey={SectionKey.VIEW_HIERARCHY}
      title={platformViewConfig.title}
      disableCollapsePersistence={disableCollapsePersistence}
    >
      {hierarchyQuery.isPending ? (
        <LoadingIndicator />
      ) : hierarchyQuery.isError ? (
        <LoadingError
          message={getRequestErrorUserMessage(
            hierarchyQuery.error,
            t('Failed to load view hierarchy.')
          )}
          onRetry={hierarchyQuery.refetch}
        />
      ) : (
        <ErrorBoundary mini>
          <LazyLoad
            LazyComponent={ViewHierarchy}
            viewHierarchy={hierarchy}
            platform={platform}
            emptyMessage={platformViewConfig.emptyMessage}
            showWireframe={platformViewConfig.showWireframe}
            nodeField={platformViewConfig.nodeField}
          />
        </ErrorBoundary>
      )}
    </FoldSection>
  );
}
