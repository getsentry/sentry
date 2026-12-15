import {Fragment, useState, type ReactNode} from 'react';
import {IconArrow} from '@sentry/icons/arrow';
import {IconSearch} from '@sentry/icons/search';

import {Button} from '@sentry/scraps/button';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {InputGroup} from '@sentry/scraps/input';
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
import type {IntegrationRepos} from 'sentry/views/onboarding/checklistWorkflow/useChecklistScmData';

// Enough to pick from at a glance. Longer lists are reached through search.
const VISIBLE_REPO_COUNT = 6;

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
      description={t(
        'Choose where your code lives. Sentry reads it to suggest how to set up.'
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
            <Stack gap="xl">
              {integrationRepos.map(entry => (
                <ConnectedAccount key={entry.integration.id} entry={entry} />
              ))}
            </Stack>
          ) : null}
          <Stack gap="md">
            <Text bold>
              {integrationRepos.length > 0
                ? t('Connect another account')
                : t('Connect a provider')}
            </Text>
            <ProviderButtons />
          </Stack>
        </Stack>
      )}
    </ChecklistStep>
  );
}

/**
 * A full-width button: icon, label, then an arrow to show it moves on.
 */
function ArrowButton({
  busy,
  detail,
  icon,
  isSelected,
  label,
  onClick,
}: {
  label: string;
  onClick: () => void;
  busy?: boolean;
  detail?: ReactNode;
  icon?: ReactNode;
  isSelected?: boolean;
}) {
  return (
    <Button
      size="md"
      variant={isSelected ? 'primary' : 'secondary'}
      icon={icon}
      busy={busy}
      aria-pressed={isSelected}
      onClick={onClick}
    >
      <Flex flexGrow={1} justify="between" align="center" gap="md">
        <Text bold={false} align="left" ellipsis>
          {label}
        </Text>
        <Flex align="center" gap="md">
          {detail}
          <IconArrow direction="right" size="sm" />
        </Flex>
      </Flex>
    </Button>
  );
}

function ConnectedAccount({entry}: {entry: IntegrationRepos}) {
  const {selections, selectRepo} = useChecklistSelections();
  const [query, setQuery] = useState('');
  const {integration, repos} = entry;

  const search = query.trim().toLowerCase();
  const matches = search
    ? repos.filter(repo => repo.identifier.toLowerCase().includes(search))
    : repos;
  const visible = matches.slice(0, VISIBLE_REPO_COUNT);
  const hiddenCount = matches.length - visible.length;

  return (
    <Stack as="section" aria-label={integration.name} gap="md">
      <Flex align="center" gap="sm">
        {getIntegrationIcon(integration.provider.key)}
        <Text bold size="lg">
          {integration.name}
        </Text>
        <Text variant="muted">{integration.provider.name}</Text>
      </Flex>
      {entry.isPending ? (
        <Loading label={t('Loading repos exposed by %s', integration.name)} />
      ) : entry.isError ? (
        <Text variant="danger">
          {t('Failed to load repos exposed by %s', integration.name)}
        </Text>
      ) : repos.length === 0 ? (
        <Text variant="muted">
          {t('%s does not give Sentry access to any repos yet.', integration.name)}
        </Text>
      ) : (
        <Fragment>
          {repos.length > VISIBLE_REPO_COUNT ? (
            <InputGroup>
              <InputGroup.LeadingItems disablePointerEvents>
                <IconSearch />
              </InputGroup.LeadingItems>
              <InputGroup.Input
                size="md"
                aria-label={t('Search repositories in %s', integration.name)}
                placeholder={t('Search %s repositories', repos.length)}
                value={query}
                onChange={event => setQuery(event.target.value)}
              />
            </InputGroup>
          ) : null}
          <Stack role="list" gap="xs">
            {visible.map(repo => (
              <Stack key={repo.identifier} role="listitem">
                <ArrowButton
                  label={repo.identifier}
                  isSelected={
                    selections.repo?.integrationId === integration.id &&
                    selections.repo.identifier === repo.identifier
                  }
                  onClick={() =>
                    selectRepo({
                      integrationId: integration.id,
                      identifier: repo.identifier,
                    })
                  }
                />
              </Stack>
            ))}
          </Stack>
          {visible.length === 0 ? (
            <Text variant="muted">{t('No repositories match.')}</Text>
          ) : hiddenCount > 0 ? (
            <Text size="sm" variant="muted">
              {t('%s more. Search to find them.', hiddenCount)}
            </Text>
          ) : null}
        </Fragment>
      )}
    </Stack>
  );
}

/**
 * Starts the install for a provider. Installing is the first write in this
 * flow: once it finishes, the new account joins the connected list above.
 */
function ProviderButtons() {
  const organization = useOrganization();
  const {scm} = useChecklistData();
  const {state, startFlow} = useAddIntegration();
  const {primaryProviders, moreProviders} = partitionScmProviders(
    scm.providers.scmProviders
  );

  const install = (provider: IntegrationProvider) =>
    startFlow({
      provider,
      organization,
      analyticsParams: INSTALL_ANALYTICS,
      onInstall: () => scm.providers.refetchIntegrations(),
    });

  return (
    <Stack gap="xs">
      {primaryProviders.map(provider => (
        <ArrowButton
          key={provider.key}
          label={provider.name}
          icon={getIntegrationIcon(provider.key, 'sm')}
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
            <OverlayTrigger.Button {...triggerProps} size="md">
              <Text bold={false}>{t('More providers')}</Text>
            </OverlayTrigger.Button>
          )}
        />
      ) : null}
    </Stack>
  );
}
