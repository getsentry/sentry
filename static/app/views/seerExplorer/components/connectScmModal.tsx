import {Fragment, useEffect, useId, useState} from 'react';
import {useQuery, useQueryClient} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {LinkButton} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {openModal, type ModalRenderProps} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';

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
import {useOrganization} from 'sentry/utils/useOrganization';
import {organizationConfigIntegrationsQueryOptions} from 'sentry/views/settings/organizationRepositories/hooks/organizationConfigIntegrationsQueryOptions';

import {repoAccessInstallScope, repoAccessQueryOptions} from './repoAccessQuery';

interface ConnectScmModalProps extends ModalRenderProps {
  repoName: string | null;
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
  isFromLink,
  onAccess,
}: Pick<ConnectScmModalProps, 'repoName' | 'inputId' | 'isFromLink' | 'onAccess'> & {
  organization: Organization;
}) {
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
        inputId={inputId}
        isFromLink={isFromLink}
        onAccess={onAccess}
      />
    ),
    {closeEvents: 'escape-key'}
  );
}

function ConnectScmModal({
  repoName,
  inputId,
  isFromLink,
  onAccess,
  ...modalProps
}: ConnectScmModalProps) {
  const {Header, Body} = modalProps;
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const {data, isPending, isLoadingError} = useQuery(
    organizationConfigIntegrationsQueryOptions({organization})
  );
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
      <Header closeButton>
        <Text size="lg">{t('Connect source control')}</Text>
      </Header>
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
      <Header closeButton>
        <Text size="lg">{t('Connect source control')}</Text>
      </Header>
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
