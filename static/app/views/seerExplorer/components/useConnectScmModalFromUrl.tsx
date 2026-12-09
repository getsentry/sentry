import {useEffect} from 'react';
import {useQueryClient} from '@tanstack/react-query';
import {parseAsString, useQueryState} from 'nuqs';

import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import {canManageIntegrations} from 'sentry/utils/integrationUtil';
import {useOrganization} from 'sentry/utils/useOrganization';

import {repoAccessQueryOptions} from './repoAccessQuery';

const CONNECT_SCM_REPO_PARAM = 'connectScmRepo';

// The modal pulls in every integration install pipeline; only this deep link needs it.
function loadConnectScmModal() {
  return import('./connectScmModal');
}

export function useConnectScmModalFromUrl() {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const [repoParam, setRepoParam] = useQueryState(
    CONNECT_SCM_REPO_PARAM,
    parseAsString.withOptions({history: 'replace'})
  );
  const canInstall = canManageIntegrations(organization);
  const hasPrompt = organization.features.includes('ask-seer-scm-connect-prompt');

  useEffect(() => {
    if (repoParam === null) {
      return;
    }
    setRepoParam(null);
    if (!canInstall || !hasPrompt) {
      return;
    }
    const repoName = repoParam.trim() || null;
    // Another owner may have fixed it already, or this is a second click on the same link, so
    // check first. If the check fails, open the modal anyway.
    queryClient
      .fetchQuery(repoAccessQueryOptions({orgSlug: organization.slug, repoName}))
      .then(
        response => response.json.status,
        () => null
      )
      .then(async status => {
        if (status === 'found') {
          toast.success(
            repoName
              ? t('Seer can already access %s.', repoName)
              : t('Source control is already connected.')
          );
          return;
        }
        if (status === 'repos_syncing') {
          // Connected already, and Sentry is still importing the repos: connecting again would
          // install a second copy.
          toast.success(
            t(
              'Source control is already connected. Sentry is still importing repositories.'
            )
          );
          return;
        }
        const {openConnectScmModal} = await loadConnectScmModal();
        openConnectScmModal({
          organization,
          repoName,
          isFromLink: true,
          // In the chat, the chat going on is the sign it worked. Here, nothing else says so.
          onAccess: () =>
            toast.success(
              repoName
                ? t('Seer can access %s now.', repoName)
                : t('Source control is connected.')
            ),
        });
      });
  }, [repoParam, setRepoParam, canInstall, hasPrompt, queryClient, organization]);
}
