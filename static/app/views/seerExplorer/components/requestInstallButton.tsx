import {useMutation} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';

export const SCM_CATEGORY = 'source code management';

export type RequestFailureReason = 'repo_not_in_sentry';

export function getRequestInstallKey(pauseId?: string) {
  return ['seer-explorer-request-scm-install', {pauseId}] as const;
}

export function getTitles(repoName: string | null) {
  if (!repoName) {
    return {
      checking: t('Checking whether source control is connected'),
      couldntCheck: t("Couldn't check whether source control is connected"),
      cant: t("Seer can't see this organization's repos"),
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

export function RequestInstallButton({
  failureReason,
  message,
  pauseId,
  repoName,
  requested,
}: {
  failureReason: RequestFailureReason | undefined;
  message: string;
  repoName: string | null;
  requested: boolean;
  pauseId?: string;
}) {
  const organization = useOrganization();
  const request = useMutation({
    mutationKey: getRequestInstallKey(pauseId),
    gcTime: Infinity,
    mutationFn: (requestMessage: string) =>
      fetchMutation({
        url: getApiUrl('/organizations/$organizationIdOrSlug/integration-requests/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        method: 'POST',
        data: {
          providerType: 'category',
          providerSlug: SCM_CATEGORY,
          message: requestMessage,
          repoName: repoName ?? undefined,
          failureReason,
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
