import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import type {Project} from 'sentry/types/project';
import {defined} from 'sentry/utils/defined';
import {VisuallyCompleteWithData} from 'sentry/utils/performanceForSentry';
import {isNotFoundError} from 'sentry/utils/requestError/requestError';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useProjects} from 'sentry/utils/useProjects';
import {NotFoundPage} from 'sentry/views/notFoundPage';

import {DetectorDetailsContent} from './components/details';
import {useDetectorQuery} from './hooks';
import {makeMonitorBasePathname} from './pathnames';

function DetectorDetailsLoadingStates({
  detectorId,
  project,
  isFetchingProjects,
}: {
  detectorId: string;
  isFetchingProjects: boolean;
  project: Project | undefined;
}) {
  const organization = useOrganization();
  const {
    data: detector,
    isPending,
    isError,
    error,
    refetch,
  } = useDetectorQuery(detectorId);

  if (isPending || isFetchingProjects) {
    return <LoadingIndicator />;
  }

  if (isNotFoundError(error)) {
    return (
      <NotFoundPage
        title={t('Unknown Monitor')}
        parent={t('Monitors')}
        returnTo={{
          label: t('Go to monitors'),
          to: makeMonitorBasePathname(organization.slug),
        }}
      />
    );
  }

  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }

  if (!project) {
    return <LoadingError message={t('Project not found')} />;
  }

  return (
    <SentryDocumentTitle title={detector.name}>
      <DetectorDetailsContent detector={detector} project={project} />
    </SentryDocumentTitle>
  );
}

export default function DetectorDetails() {
  const params = useParams<{detectorId: string}>();
  const {projects, fetching: isFetchingProjects} = useProjects();

  const {data: detector, isPending} = useDetectorQuery(params.detectorId);

  const project = projects.find(p => p.id === detector?.projectId);

  const isLoading = isPending || isFetchingProjects;

  return (
    <VisuallyCompleteWithData
      hasData={defined(detector)}
      id="DetectorDetails-Body"
      isLoading={isLoading}
    >
      <DetectorDetailsLoadingStates
        detectorId={params.detectorId}
        project={project}
        isFetchingProjects={isFetchingProjects}
      />
    </VisuallyCompleteWithData>
  );
}
