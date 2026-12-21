import {Fragment, useEffect, useId, useState} from 'react';
import {useMutationState, useQuery, useQueryClient} from '@tanstack/react-query';
import {parseAsString, useQueryState} from 'nuqs';

import {Alert} from '@sentry/scraps/alert';
import {LinkButton} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {openModal, type ModalRenderProps} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {useSeerSupportedProviderIds} from 'sentry/components/events/autofix/utils';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {ScmProviderPills} from 'sentry/components/onboarding/scm/scmProviderPills';
import {
  PipelineModal,
  type OpenPipelineModalOptions,
} from 'sentry/components/pipeline/modal';
import {Placeholder} from 'sentry/components/placeholder';
import {t, tct} from 'sentry/locale';
import type {Integration} from 'sentry/types/integrations';
import type {Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {safeParseQueryKey} from 'sentry/utils/api/apiQueryKey';
import {canManageIntegrations} from 'sentry/utils/integrationUtil';
import {useOrganization} from 'sentry/utils/useOrganization';
import {organizationConfigIntegrationsQueryOptions} from 'sentry/views/settings/organizationRepositories/hooks/organizationConfigIntegrationsQueryOptions';

import {repoAccessInstallScope, repoAccessQueryOptions} from './repoAccessQuery';
import {
  getRequestInstallKey,
  getTitles,
  RequestInstallButton,
  type RequestFailureReason,
} from './requestInstallButton';

const CONNECT_SCM_REPO_PARAM = 'connectScmRepo';

interface ConnectScmModalProps extends ModalRenderProps {
  repoName: string | null;
  failureReason?: RequestFailureReason;
  inputId?: string;
  /** Whether a link opened the modal, rather than the chat. Its installs are recorded apart. */
  isFromLink?: boolean;
  /** When the modal closes after an install because Seer can access the repo now. */
  onAccess?: () => void;
}

export function openConnectScmModal({
  organization,
  inputId,
  repoName,
  failureReason,
  isFromLink,
  onAccess,
}: Omit<ConnectScmModalProps, keyof ModalRenderProps> & {organization: Organization}) {
  trackAnalytics('seer.explorer.connect_scm_modal.opened', {
    organization,
    source: isFromLink ? 'link' : 'chat',
    has_repo: repoName !== null,
    input_id: inputId ?? null,
  });
  openModal(
    modalProps => (
      <ConnectScmModal
        {...modalProps}
        repoName={repoName}
        failureReason={failureReason}
        inputId={inputId}
        isFromLink={isFromLink}
        onAccess={onAccess}
      />
    ),
    {closeEvents: 'escape-key'}
  );
}

export function useConnectScmModalFromUrl() {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const [repoParam, setRepoParam] = useQueryState(
    CONNECT_SCM_REPO_PARAM,
    parseAsString.withOptions({history: 'replace'})
  );
  const hasPrompt = organization.features.includes('ask-seer-scm-connect-prompt');

  useEffect(() => {
    if (repoParam === null) {
      return;
    }
    setRepoParam(null);
    if (!hasPrompt) {
      return;
    }
    const repoName = repoParam.trim() || null;
    // Another owner may have fixed it already, or this is a second click on the same link, so
    // check first. If the check fails, open the modal anyway.
    queryClient
      .fetchQuery(repoAccessQueryOptions({orgSlug: organization.slug, repoName}))
      .then(
        response => response.json,
        () => null
      )
      .then(access => {
        const status = access?.status;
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
        if (!canManageIntegrations(organization)) {
          if (status === 'repo_ambiguous') {
            toast.error(t("Seer couldn't open this repository."));
            return;
          }
          if (access?.syncFailure) {
            toast.error(t("Sentry couldn't finish importing repositories."));
            return;
          }
        }
        openConnectScmModal({
          organization,
          repoName,
          isFromLink: true,
          failureReason: status === 'repo_not_in_sentry' ? status : undefined,
          // In the chat, the chat going on is the sign it worked. Here, nothing else says so.
          onAccess: () =>
            toast.success(
              repoName
                ? t('Seer can access %s now.', repoName)
                : t('Source control is connected.')
            ),
        });
      });
  }, [repoParam, setRepoParam, hasPrompt, queryClient, organization]);
}

function ConnectScmModal({
  repoName,
  failureReason,
  inputId,
  isFromLink,
  onAccess,
  ...modalProps
}: ConnectScmModalProps) {
  const {Header, Body} = modalProps;
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const canInstall = canManageIntegrations(organization);
  const requestMessage = getTitles(repoName).requestStart;
  const requestedMessages = useMutationState({
    filters: {mutationKey: getRequestInstallKey(), status: 'success'},
    select: mutation => mutation.state.variables,
  });
  const {data, isPending, isLoadingError} = useQuery({
    ...organizationConfigIntegrationsQueryOptions({organization}),
    enabled: canInstall,
  });
  // The providers Seer can use for this org, the same list as the rest of Seer.
  const supportedProviderIds = useSeerSupportedProviderIds();
  const providers = (data?.providers ?? []).filter(provider =>
    supportedProviderIds.includes(provider.key)
  );
  const [installPipeline, setInstallPipeline] =
    useState<OpenPipelineModalOptions<'integration'>>();
  const [installed, setInstalled] = useState<Integration>();

  useEffect(() => () => installPipeline?.onClose?.(), [installPipeline]);

  function handleInstall(integration: Integration) {
    if (inputId) {
      queryClient.setQueryData(
        repoAccessInstallScope(organization.slug, inputId).queryKey,
        integration.id
      );
    }
    setInstalled(integration);

    void queryClient.invalidateQueries({
      ...apiOptions.queryFilter('/organizations/$organizationIdOrSlug/integrations/', {
        path: {organizationIdOrSlug: organization.slug},
      }),
      predicate: ({queryKey}) => {
        const query = safeParseQueryKey(queryKey)?.options.query;
        return (
          (!query?.providerKey || query.providerKey === integration.provider.key) &&
          (!query?.integrationType || query.integrationType === 'source_code_management')
        );
      },
    });
  }

  if (!canInstall) {
    return (
      <Fragment>
        <Header title={t('Connect source control')} />
        <Body>
          <Stack gap="xl" align="start">
            <Text>
              {requestMessage}{' '}
              {failureReason
                ? t('Request access from your Sentry organization owners.')
                : t('Request source control from your Sentry organization owners.')}
            </Text>
            <RequestInstallButton
              failureReason={failureReason}
              message={requestMessage}
              repoName={repoName}
              requested={requestedMessages.includes(requestMessage)}
            />
          </Stack>
        </Body>
      </Fragment>
    );
  }

  if (installed) {
    return (
      <ReposStep
        {...modalProps}
        integration={installed}
        repoName={repoName}
        inputId={inputId}
        onAccess={onAccess}
      />
    );
  }

  if (installPipeline) {
    return (
      <PipelineModal
        {...modalProps}
        type={installPipeline.type}
        provider={installPipeline.provider}
        initialData={installPipeline.initialData}
        title={installPipeline.title}
        description={installPipeline.description}
        onComplete={installPipeline.onComplete}
        onError={installPipeline.onError}
        onBack={() => setInstallPipeline(undefined)}
        closeModal={() => setInstallPipeline(undefined)}
      />
    );
  }

  return (
    <Fragment>
      <Header title={t('Connect source control')} />
      <Body>
        <Stack gap="xl">
          <Text>
            {repoName
              ? tct(
                  'Seer needs access to [repoName]. Connect the source control account it belongs to.',
                  {repoName: <Text bold>{repoName}</Text>}
                )
              : t(
                  "Seer can't see this organization's repos. Connect the source control account they're on."
                )}
          </Text>
          {isPending ? (
            <Placeholder height="36px" width="240px" />
          ) : isLoadingError ? (
            <Alert variant="danger">
              {t("Couldn't load the source control providers. Try again in a moment.")}
            </Alert>
          ) : (
            <ScmProviderPills
              analyticsFlow={isFromLink ? 'seer-explorer-link' : 'seer-explorer'}
              providers={providers}
              onInstall={handleInstall}
              openInstallPipeline={setInstallPipeline}
            />
          )}
        </Stack>
      </Body>
    </Fragment>
  );
}

interface ReposStepProps extends ModalRenderProps {
  integration: Pick<Integration, 'id' | 'name'> & {
    provider: Pick<Integration['provider'], 'name'>;
  };
  repoName: string | null;
  inputId?: string;
  onAccess?: () => void;
}

function ReposStep({
  integration,
  repoName,
  inputId,
  onAccess,
  Header,
  Body,
  closeModal,
}: ReposStepProps) {
  const organization = useOrganization();
  const standaloneCheckId = useId();
  const provider = integration.provider.name;
  const {data: access, isError} = useQuery({
    ...repoAccessQueryOptions({
      orgSlug: organization.slug,
      repoName,
      integrationId: integration.id,
      checkId: inputId ?? standaloneCheckId,
    }),
    enabled: !inputId,
  });

  const canAccess = access?.status === 'found';
  useEffect(() => {
    if (canAccess) {
      onAccess?.();
      closeModal();
    }
  }, [canAccess, onAccess, closeModal]);

  const isWaiting = access ? canAccess || access.status === 'repos_syncing' : !isError;
  const message = isWaiting ? (
    <LoadingIndicator>
      {t('Getting your repos from %s. This usually takes a few seconds.', provider)}
    </LoadingIndicator>
  ) : access?.status === 'repo_ambiguous' ? (
    <Alert variant="danger">{t("Seer couldn't open this repository.")}</Alert>
  ) : access?.syncFailure ? (
    // The import failed, not the provider's access: say so, as the chat's popup does.
    <Stack gap="md">
      <Alert variant="warning">
        {t("Sentry couldn't finish importing repositories.")}
      </Alert>
      <Flex>
        <LinkButton to={`/settings/${organization.slug}/repos/`} openInNewTab size="sm">
          {t('Go to repositories')}
        </LinkButton>
      </Flex>
    </Stack>
  ) : (
    <Alert variant="warning">
      {repoName
        ? tct(
            "Seer still can't access [repo]. On [provider], check that Sentry has access to it.",
            {repo: <Text bold>{repoName}</Text>, provider}
          )
        : tct(
            "Seer still can't see this organization's repos. On [provider], check that Sentry has access to them.",
            {provider}
          )}
    </Alert>
  );

  return (
    <Fragment>
      <Header title={t('Connect source control')} />
      <Body>
        <Stack gap="lg">
          <Text>
            {tct('[provider] connected: [account]', {
              provider,
              account: <Text bold>{integration.name}</Text>,
            })}
          </Text>
          {message}
        </Stack>
      </Body>
    </Fragment>
  );
}
