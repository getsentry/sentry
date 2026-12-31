import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import {isNotFoundError} from 'sentry/utils/requestError/requestError';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useProjects} from 'sentry/utils/useProjects';
import {NotFoundPage} from 'sentry/views/notFoundPage';

import {EditExistingDetectorForm} from './components/forms';
import {DetectorFormProvider} from './components/forms/context';
import {useDetectorQuery} from './hooks';
import {makeMonitorBasePathname} from './pathnames';

export default function DetectorEdit() {
  const params = useParams<{detectorId: string}>();
  const {projects, fetching: isFetchingProjects} = useProjects();

  const organization = useOrganization();
  const {
    data: detector,
    isPending,
    isError,
    error,
    refetch,
  } = useDetectorQuery(params.detectorId);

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

  const project = projects.find(p => p.id === detector.projectId);
  if (!project) {
    return <LoadingError message={t('Project not found')} />;
  }

  return (
    <DetectorFormProvider detectorType={detector.type} detector={detector}>
      <EditExistingDetectorForm detector={detector} project={project} />
    </DetectorFormProvider>
  );
}
