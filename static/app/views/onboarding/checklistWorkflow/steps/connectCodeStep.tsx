import {useMemo, useState, type ReactNode} from 'react';
import styled from '@emotion/styled';
import {IconAdd} from '@sentry/icons/add';
import {IconArrow} from '@sentry/icons/arrow';
import {SvgIcon} from '@sentry/icons/svgIcon';

import {Button} from '@sentry/scraps/button';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {Input} from '@sentry/scraps/input';
import {Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {partitionScmProviders} from 'sentry/components/onboarding/scm/scmProviderOrder';
import {t, tct} from 'sentry/locale';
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
      description={tct(
        'Connecting a repo to a project enables [suspectCommits:Suspect Commits] on issues, [suggestedAssignees:Suggested Assignees] based on code owners, the ability to mark an issue [resolvedViaCommit:Resolved via Commit or PR], and is a requirement for [seer:Seer].',
        {
          suspectCommits: (
            <ExternalLink href="https://docs.sentry.io/product/issues/suspect-commits/" />
          ),
          suggestedAssignees: (
            <ExternalLink href="https://docs.sentry.io/product/issues/ownership-rules/#code-owners" />
          ),
          resolvedViaCommit: (
            <ExternalLink href="https://docs.sentry.io/product/releases/associate-commits/#associate-commits-with-a-release" />
          ),
          seer: (
            <ExternalLink href="https://docs.sentry.io/product/ai-in-sentry/seer/#seer-capabilities" />
          ),
        }
      )}
      footerEnd={
        <Button variant="transparent" onClick={() => selectRepo(null)}>
          {t('Continue without code')}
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
            // adding an account folds into one menu.
            <Stack gap="lg">
              <ConnectedRepos />
              <Flex>
                <ConnectAnotherAccountMenu />
              </Flex>
            </Stack>
          ) : (
            <Stack gap="md">
              <Text bold>{t('Connect a provider')}</Text>
              <ProviderButtons />
            </Stack>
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
 * A full-width button: icon, label, then an arrow to show it moves on.
 */
function ArrowButton({
  busy,
  icon,
  label,
  onClick,
}: {
  label: string;
  onClick: () => void;
  busy?: boolean;
  icon?: ReactNode;
}) {
  return (
    <LargeButton size="md" icon={icon} busy={busy} onClick={onClick}>
      <Flex flexGrow={1} justify="between" align="center" gap="md" padding="md 0">
        <Text bold={false} size="lg" align="left" ellipsis>
          {label}
        </Text>
        <IconArrow direction="right" />
      </Flex>
    </LargeButton>
  );
}

// Button sizes stop at `md`, a fixed 36px, which is too small for the main
// actions on the page. Freeing the height lets padding inside set it.
const LargeButton = styled(Button)`
  height: auto;
`;

const LargeOverlayTriggerButton = styled(OverlayTrigger.Button)`
  height: auto;
`;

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

function ConnectAnotherAccountMenu() {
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
          {t('Connect another account')}
        </OverlayTrigger.Button>
      )}
    />
  );
}

function ProviderButtons() {
  const {scm} = useChecklistData();
  const {install, state} = useInstallProvider();
  const {primaryProviders, moreProviders} = partitionScmProviders(
    scm.providers.scmProviders
  );

  return (
    <Stack gap="md">
      {primaryProviders.map(provider => (
        <ArrowButton
          key={provider.key}
          label={provider.name}
          icon={getIntegrationIcon(provider.key)}
          busy={state.status === 'installing' && state.providerKey === provider.key}
          onClick={() => install(provider)}
        />
      ))}
      {moreProviders.length > 0 ? (
        <DropdownMenu
          items={moreProviders.map(provider => ({
            key: provider.key,
            label: provider.name,
            leadingItems: getIntegrationIcon(provider.key, 'sm'),
            onAction: () => install(provider),
          }))}
          trigger={triggerProps => (
            // An empty icon holds the space of the provider icons above, so
            // the labels line up.
            <LargeOverlayTriggerButton
              {...triggerProps}
              size="md"
              icon={<SvgIcon size="md" role="presentation" />}
            >
              <Flex padding="md 0">
                <Text bold={false} size="lg">
                  {t('More providers')}
                </Text>
              </Flex>
            </LargeOverlayTriggerButton>
          )}
        />
      ) : null}
    </Stack>
  );
}
