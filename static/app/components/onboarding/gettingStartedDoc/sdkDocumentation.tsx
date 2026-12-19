import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import type {PlatformIntegration, Project} from 'sentry/types/project';

import {useLoadGettingStarted} from './utils/useLoadGettingStarted';
import {DeprecatedPlatformInfo} from './deprecatedPlatformInfo';
import {OnboardingLayout} from './onboardingLayout';
import type {DocsFlow, ProductSolution} from './types';

type SdkDocumentationProps = {
  activeProductSelection: ProductSolution[];
  organization: Organization;
  platform: PlatformIntegration;
  project: Project;
  docsFlow?: DocsFlow;
  docsPart?: 'setup' | 'verify';
  hideProductSelection?: boolean;
  onProductSelectionSync?: (products: ProductSolution[]) => void;
};

// Loads the component containing the documentation for the specified platform
export function SdkDocumentation({
  platform,
  project,
  activeProductSelection,
  docsFlow,
  organization,
  docsPart,
  hideProductSelection,
  onProductSelectionSync,
}: SdkDocumentationProps) {
  const {isLoading, isError, dsn, docs, refetch, projectKeyId} = useLoadGettingStarted({
    orgSlug: organization.slug,
    projSlug: project.slug,
    platform,
  });

  if (isLoading) {
    return <LoadingIndicator />;
  }

  // isError only reflects the project keys request; docs import failures resolve to `docs === null`.
  if (isError) {
    return (
      <LoadingError
        message={t(
          'We encountered an issue while loading Client Keys for this getting started documentation.'
        )}
        onRetry={refetch}
      />
    );
  }

  if (!dsn) {
    return (
      <LoadingError
        message={t(
          'We encountered an issue while loading the DSN for this getting started documentation.'
        )}
        onRetry={refetch}
      />
    );
  }

  if (platform.deprecated) {
    return <DeprecatedPlatformInfo dsn={dsn} platform={platform} />;
  }

  if (!docs) {
    return (
      <LoadingError
        message={t(
          'The getting started documentation for this platform is currently unavailable.'
        )}
      />
    );
  }

  if (!projectKeyId) {
    return (
      <LoadingError
        message={t(
          'We encountered an issue while loading Client Keys for this getting started documentation.'
        )}
        onRetry={refetch}
      />
    );
  }

  return (
    <OnboardingLayout
      docsConfig={docs}
      dsn={dsn}
      activeProductSelection={activeProductSelection}
      docsFlow={docsFlow}
      docsPart={docsPart}
      hideProductSelection={hideProductSelection}
      platformKey={platform.id}
      project={project}
      projectKeyId={projectKeyId}
      onProductSelectionSync={onProductSelectionSync}
    />
  );
}
