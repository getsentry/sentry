import {useMutation} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';

// Source control's category in the integrations directory. A member's request sends the owners
// there, and so does the popup when Seer couldn't open the repo for a reason it can't name.
export const SCM_CATEGORY = 'source code management';

export type RequestFailureReason = 'repo_not_in_sentry';

/**
 * The key of a member's requests to the owners during one pause. The requests live in the query
 * client rather than in the popup, so moving the chat in or out of its popped-out window (which
 * remounts the popup) doesn't forget them.
 */
export function getRequestInstallKey(pauseId?: string) {
  return ['seer-explorer-request-scm-install', {pauseId}] as const;
}

/**
 * How the popup names what Seer couldn't reach: a repo, or, when a list of repos came back empty
 * because no source control is connected, the organization's repos.
 */
export function getTitles(repoName: string | null) {
  if (!repoName) {
    return {
      checking: t('Checking whether source control is connected'),
      couldntCheck: t("Couldn't check whether source control is connected"),
      cant: t("Seer can't see this organization's repos"),
      // How a member's request to the owners starts.
      requestStart: t("Seer can't see this organization's repos."),
    };
  }
  return {
    checking: t('Checking whether Seer can access %s', repoName),
    couldntCheck: t("Couldn't check whether Seer can access %s", repoName),
    cant: t("Seer can't access %s", repoName),
    requestStart: t("Seer can't access %s.", repoName),
  };
}

/**
 * For members, who can't install integrations: emails the organization's owners to install
 * source control, with why Seer needs it.
 */
export function RequestInstallButton({
  failureReason,
  message,
  pauseId,
  repoName,
  requested,
}: {
  failureReason: RequestFailureReason | undefined;
  message: string;
  /** Null when there's no repo: a list of repos came back empty. */
  repoName: string | null;
  requested: boolean;
  pauseId?: string;
}) {
  const organization = useOrganization();
  const request = useMutation({
    mutationKey: getRequestInstallKey(pauseId),
    // Keep the request for as long as the page is open, however long the popup is gone.
    gcTime: Infinity,
    mutationFn: (requestMessage: string) =>
      fetchMutation({
        url: getApiUrl('/organizations/$organizationIdOrSlug/integration-requests/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        method: 'POST',
        // Any source control integration will do, and the message says what for.
        data: {
          providerType: 'category',
          providerSlug: SCM_CATEGORY,
          message: requestMessage,
          repoName: repoName ?? undefined,
          failureReason,
          // Links the request to the popup in analytics.
          seerInputId: pauseId,
        },
      }),
    onSuccess: () => {
      toast.success(t('Request sent to your organization owners.'));
    },
    onError: () => {
      toast.error(t('Error sending the request'));
    },
  });

  return (
    <Button
      size="sm"
      variant="primary"
      busy={request.isPending}
      disabled={request.isPending || requested}
      onClick={() => request.mutate(message)}
    >
      {failureReason
        ? requested
          ? t('Access requested')
          : t('Request access')
        : requested
          ? t('Installation requested')
          : t('Request installation')}
    </Button>
  );
}
