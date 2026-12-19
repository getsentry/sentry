import {useMemo, useState} from 'react';
import {IconAdd} from '@sentry/icons/add';
import {IconChevron} from '@sentry/icons/chevron';

import {Button} from '@sentry/scraps/button';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {Input} from '@sentry/scraps/input';
import {Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {partitionScmProviders} from 'sentry/components/onboarding/scm/scmProviderOrder';
import {t} from 'sentry/locale';
import type {IntegrationProvider} from 'sentry/types/integrations';
import {useAddIntegration} from 'sentry/utils/integrations/useAddIntegration';
import {getIntegrationIcon} from 'sentry/utils/integrationUtil';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {useChecklistData} from 'sentry/views/onboarding/checklistWorkflow/checklistDataContext';
import {Loading} from 'sentry/views/onboarding/checklistWorkflow/checklistDebug';
import {ChecklistStep} from 'sentry/views/onboarding/checklistWorkflow/checklistLayout';

import {RepoPickerTable, useRepoSearch} from './repoPickerTable';

// Settings lists SCM providers in this order too.
const SCM_PROVIDER_ORDER = [
  'github',
  'github_enterprise',
  'gitlab',
  'bitbucket',
  'bitbucket_server',
  'vsts',
];

const INSTALL_ANALYTICS = {
  view: 'onboarding',
  variant: 'scm',
  referrer: 'onboarding-checklist',
  already_installed: false,
} as const;

export function ConnectCodeStep() {
  const {scm} = useChecklistData();
  const {selectRepo} = useChecklistSelections();
  const {providers, integrationRepos} = scm;

  return (
    <ChecklistStep
      title={t('Connect code')}
      footerEnd={
        <Button variant="transparent" onClick={() => selectRepo(null)}>
          <Flex as="span" align="center" gap="xs">
            {t('Continue without code')}
            <IconChevron direction="right" size="xs" aria-hidden />
          </Flex>
        </Button>
      }
    >
      {providers.isPending ? (
        <Loading label={t('Loading SCM providers and connected integrations')} />
      ) : providers.isError ? (
        <Text variant="danger">{t('Failed to load SCM providers')}</Text>
      ) : (
        <Stack gap="2xl">
          {integrationRepos.length > 0 ? (
            // Picking a repo is the main path once code is connected, so
            // connecting a new provider folds into one menu.
            <Stack gap="lg">
              <ConnectedRepos />
              <Flex>
                <ConnectProviderMenu />
              </Flex>
            </Stack>
          ) : (
            <ProviderButtons />
          )}
        </Stack>
      )}
    </ChecklistStep>
  );
}

/**
 * The accounts already connected, one table per provider, with a search over
 * every account's repos.
 */
function ConnectedRepos() {
  const {scm} = useChecklistData();
  const {selections, selectRepo} = useChecklistSelections();
  const [query, setQuery] = useState('');
  const {integrationRepos, providers} = scm;

  const allRepos = useMemo(
    () => integrationRepos.flatMap(entry => entry.repos),
    [integrationRepos]
  );
  const repoMatches = useRepoSearch(allRepos, query);

  const installationsByProviderKey = Object.groupBy(
    integrationRepos,
    entry => entry.integration.provider.key
  );
  const getOrder = (key: string) => {
    const index = SCM_PROVIDER_ORDER.indexOf(key);
    return index === -1 ? SCM_PROVIDER_ORDER.length : index;
  };
  const connectedProviders = providers.scmProviders
    .filter(provider => installationsByProviderKey[provider.key])
    .toSorted(
      (a, b) => getOrder(a.key) - getOrder(b.key) || a.name.localeCompare(b.name)
    );

  return (
    <Stack gap="lg">
      <Input
        type="search"
        aria-label={t('Search repositories')}
        placeholder={t('Search repositories')}
        value={query}
        onChange={event => setQuery(event.target.value)}
      />
      {connectedProviders.map(provider => (
        <RepoPickerTable
          key={provider.key}
          provider={provider}
          installations={installationsByProviderKey[provider.key] ?? []}
          repoMatches={repoMatches}
          selection={selections.repo}
          onPick={selectRepo}
        />
      ))}
    </Stack>
  );
}

/**
 * Starts the install for a provider. Installing is the first write in this
 * flow: once it finishes, the new account joins the connected list above.
 */
function useInstallProvider() {
  const organization = useOrganization();
  const {scm} = useChecklistData();
  const {state, startFlow} = useAddIntegration();

  const install = (provider: IntegrationProvider) =>
    startFlow({
      provider,
      organization,
      analyticsParams: INSTALL_ANALYTICS,
      onInstall: () => scm.providers.refetchIntegrations(),
    });

  return {install, state};
}

function ConnectProviderMenu() {
  const {scm} = useChecklistData();
  const {install, state} = useInstallProvider();
  const {primaryProviders, moreProviders} = partitionScmProviders(
    scm.providers.scmProviders
  );

  return (
    <DropdownMenu
      items={[...primaryProviders, ...moreProviders].map(provider => ({
        key: provider.key,
        label: provider.name,
        leadingItems: getIntegrationIcon(provider.key, 'sm'),
        onAction: () => install(provider),
      }))}
      trigger={triggerProps => (
        <OverlayTrigger.Button
          {...triggerProps}
          icon={<IconAdd />}
          busy={state.status === 'installing'}
        >
          {t('Connect new provider')}
        </OverlayTrigger.Button>
      )}
    />
  );
}

/**
 * The main providers as buttons, and the rest in a More providers menu.
 */
function ProviderButtons() {
  const {scm} = useChecklistData();
  const {install, state} = useInstallProvider();
  const {primaryProviders, moreProviders} = partitionScmProviders(
    scm.providers.scmProviders
  );

  const providerButton = (provider: IntegrationProvider) => (
    <Button
      key={provider.key}
      icon={getIntegrationIcon(provider.key)}
      busy={state.status === 'installing' && state.providerKey === provider.key}
      onClick={() => install(provider)}
    >
      {provider.name}
    </Button>
  );

  return (
    <Stack gap="md">
      {primaryProviders.map(providerButton)}
      {moreProviders.length > 0 ? (
        <DropdownMenu
          items={moreProviders.map(provider => ({
            key: provider.key,
            label: provider.name,
            leadingItems: getIntegrationIcon(provider.key, 'sm'),
            onAction: () => install(provider),
          }))}
          trigger={triggerProps => (
            // The trigger's own chevron sits on the far edge. This one stays
            // beside the label, centered like the providers above.
            <OverlayTrigger.Button
              {...triggerProps}
              variant="transparent"
              showChevron={false}
            >
              <Flex as="span" align="center" gap="xs">
                {t('More providers')}
                <IconChevron direction="down" size="xs" aria-hidden />
              </Flex>
            </OverlayTrigger.Button>
          )}
        />
      ) : null}
    </Stack>
  );
}
