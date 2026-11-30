import {Fragment, useEffect, useState} from 'react';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {parseAsString, useQueryState} from 'nuqs';

import {Alert} from '@sentry/scraps/alert';
import {Stack} from '@sentry/scraps/layout';
import {openModal, type ModalRenderProps} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';

import {ScmProviderPills} from 'sentry/components/onboarding/scm/scmProviderPills';
import {
  PipelineModal,
  type OpenPipelineModalOptions,
} from 'sentry/components/pipeline/modal';
import {Placeholder} from 'sentry/components/placeholder';
import {t, tct} from 'sentry/locale';
import type {Integration} from 'sentry/types/integrations';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {safeParseQueryKey} from 'sentry/utils/api/apiQueryKey';
import {canManageIntegrations} from 'sentry/utils/integrationUtil';
import {useOrganization} from 'sentry/utils/useOrganization';
import {organizationConfigIntegrationsQueryOptions} from 'sentry/views/settings/organizationRepositories/hooks/organizationConfigIntegrationsQueryOptions';

import {repoAccessInstallScope} from './repoAccessQuery';

const SEER_SCM_PROVIDERS = new Set(['github', 'github_enterprise', 'gitlab']);

const CONNECT_SCM_REPO_PARAM = 'connectScmRepo';

interface ConnectScmModalProps extends ModalRenderProps {
  repoName: string;
  inputId?: string;
}

export function openConnectScmModal({
  repoName,
  inputId,
}: Pick<ConnectScmModalProps, 'repoName' | 'inputId'>) {
  openModal(
    modalProps => (
      <ConnectScmModal {...modalProps} repoName={repoName} inputId={inputId} />
    ),
    {closeEvents: 'escape-key'}
  );
}

export function useConnectScmModalFromUrl() {
  const organization = useOrganization();
  const [repoName, setRepoName] = useQueryState(
    CONNECT_SCM_REPO_PARAM,
    parseAsString.withOptions({history: 'replace'})
  );
  const canInstall = canManageIntegrations(organization);
  const hasPrompt = organization.features.includes('ask-seer-scm-connect-prompt');

  useEffect(() => {
    if (repoName === null) {
      return;
    }
    setRepoName(null);
    const name = repoName.trim();
    if (!name || !canInstall || !hasPrompt) {
      return;
    }
    openConnectScmModal({repoName: name});
  }, [repoName, setRepoName, canInstall, hasPrompt]);
}

function ConnectScmModal({repoName, inputId, ...modalProps}: ConnectScmModalProps) {
  const {Header, Body, closeModal} = modalProps;
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const {data, isPending, isLoadingError} = useQuery(
    organizationConfigIntegrationsQueryOptions({organization})
  );
  const providers = (data?.providers ?? []).filter(provider =>
    SEER_SCM_PROVIDERS.has(provider.key)
  );
  const [installPipeline, setInstallPipeline] =
    useState<OpenPipelineModalOptions<'integration'>>();

  useEffect(() => () => installPipeline?.onClose?.(), [installPipeline]);

  function handleInstall(integration: Integration) {
    if (inputId) {
      queryClient.setQueryData(
        repoAccessInstallScope(organization.slug, inputId).queryKey,
        integration.id
      );
    }
    closeModal();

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
            {tct(
              'Seer needs access to [repoName]. Connect the source control account it belongs to.',
              {repoName: <Text bold>{repoName}</Text>}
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
              analyticsFlow="seer-explorer"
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
