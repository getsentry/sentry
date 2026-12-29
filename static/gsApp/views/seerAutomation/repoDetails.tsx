import {useEffect, useEffectEvent} from 'react';
import {useLocation, useNavigate} from 'react-router';
import {useQuery} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {DrawerBody, DrawerHeader, useDrawer} from '@sentry/scraps/drawer';
import {Flex} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {useIsSeerSupportedProvider} from 'sentry/components/events/autofix/utils';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {NoAccess} from 'sentry/components/noAccess';
import {RepoProviderIcon} from 'sentry/components/repositories/repoProviderIcon';
import {repositoryWithSettingsApiOptions} from 'sentry/components/repositories/repositoryWithSettingsApiOptions';
import {RepoDetailsForm} from 'sentry/components/seer/repoDetails/repoDetailsForm';
import {t} from 'sentry/locale';
import {orgHasCodeReviewFeature} from 'sentry/utils/seer/orgHasCodeReviewFeature';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';

export default function SeerRepoDetails() {
  const {search} = useLocation();
  const {repoId} = useParams<{repoId: string}>();
  const navigate = useNavigate();
  const organization = useOrganization();
  const {openDrawer} = useDrawer();

  const isSupportedProvider = useIsSeerSupportedProvider();

  const hasCodeReviewAccess = orgHasCodeReviewFeature(organization);

  const {
    data: repoWithSettings,
    error,
    isPending,
    refetch,
  } = useQuery({
    ...repositoryWithSettingsApiOptions(organization, repoId ?? ''),
    enabled: !!repoId && hasCodeReviewAccess,
  });

  const returnToList = useEffectEvent(() => {
    navigate({pathname: `/settings/${organization.slug}/seer/repos/`, search});
  });

  useEffect(() => {
    if (!repoId) {
      return;
    }

    openDrawer(
      () => (
        <AnalyticsArea name="repo-details">
          <DrawerHeader>
            {repoWithSettings && (
              <ExternalLink href={repoWithSettings.url}>
                <Flex align="center" gap="md" height="100%">
                  <RepoProviderIcon size="md" provider={repoWithSettings.provider.id} />
                  <Text monospace>{repoWithSettings.name}</Text>
                </Flex>
              </ExternalLink>
            )}
          </DrawerHeader>
          <DrawerBody>
            {!hasCodeReviewAccess && <NoAccess />}
            {hasCodeReviewAccess && isPending && <LoadingIndicator />}
            {hasCodeReviewAccess && error && <LoadingError onRetry={refetch} />}
            {hasCodeReviewAccess &&
              repoWithSettings &&
              (isSupportedProvider(repoWithSettings.provider) ? (
                <RepoDetailsForm
                  organization={organization}
                  repoWithSettings={repoWithSettings}
                />
              ) : (
                <Alert variant="warning">
                  {t('Seer is not supported for this repository.')}
                </Alert>
              ))}
          </DrawerBody>
        </AnalyticsArea>
      ),
      {
        ariaLabel: t('Repository Details'),
        drawerKey: 'repo-details-drawer',
        resizable: true,
        onClose: () => returnToList(),
        shouldCloseOnLocationChange: nextLocation =>
          !nextLocation.pathname.endsWith(`/seer/repos/${repoId}/`),
      }
    );
  }, [
    error,
    hasCodeReviewAccess,
    isPending,
    isSupportedProvider,
    openDrawer,
    organization,
    refetch,
    repoId,
    repoWithSettings,
  ]);

  return null;
}
