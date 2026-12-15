import {Fragment, useRef, useState, type ReactNode} from 'react';
import styled from '@emotion/styled';
import {IconArrow} from '@sentry/icons/arrow';
import {IconSearch} from '@sentry/icons/search';

import {Button} from '@sentry/scraps/button';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {InputGroup} from '@sentry/scraps/input';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';
import {useVirtualRows} from '@sentry/scraps/useVirtualRows';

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

// Accounts can share thousands of repos, so the list scrolls inside a fixed
// height and only renders the rows in view.
const REPO_LIST_MAX_HEIGHT = 400;
const ESTIMATED_REPO_ROW_HEIGHT = 40;
// Matches the `xs` space between rows.
const REPO_LIST_INSET = 4;
// A search box is noise for a list that fits without scrolling.
const SEARCH_MIN_REPO_COUNT = 8;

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
  icon,
  isLarge,
  isSelected,
  label,
  onClick,
}: {
  label: string;
  onClick: () => void;
  busy?: boolean;
  icon?: ReactNode;
  isLarge?: boolean;
  isSelected?: boolean;
}) {
  const ButtonComponent = isLarge ? LargeButton : Button;
  return (
    <ButtonComponent
      size="md"
      variant={isSelected ? 'primary' : 'secondary'}
      icon={icon}
      busy={busy}
      aria-pressed={isSelected}
      onClick={onClick}
    >
      <Flex
        flexGrow={1}
        justify="between"
        align="center"
        gap="md"
        padding={isLarge ? 'md 0' : undefined}
      >
        <Text bold={false} size={isLarge ? 'lg' : 'md'} align="left" ellipsis>
          {label}
        </Text>
        <IconArrow direction="right" size={isLarge ? 'md' : 'sm'} />
      </Flex>
    </ButtonComponent>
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

function ConnectedAccount({entry}: {entry: IntegrationRepos}) {
  const [query, setQuery] = useState('');
  const {integration, repos} = entry;

  const search = query.trim().toLowerCase();
  const matches = search
    ? repos.filter(repo => repo.identifier.toLowerCase().includes(search))
    : repos;

  return (
    <Stack as="section" aria-label={integration.name} gap="md">
      <Flex align="center" gap="sm">
        {getIntegrationIcon(integration.provider.key)}
        <Text bold size="lg">
          {integration.name}
        </Text>
        <Text variant="muted">{integration.provider.name}</Text>
        {repos.length > 0 ? (
          <Text variant="muted">{t('%s repos', repos.length)}</Text>
        ) : null}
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
          {repos.length >= SEARCH_MIN_REPO_COUNT ? (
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
          {matches.length === 0 ? (
            <Text variant="muted">{t('No repositories match.')}</Text>
          ) : (
            <RepoList integrationId={integration.id} repos={matches} />
          )}
        </Fragment>
      )}
    </Stack>
  );
}

function RepoList({
  integrationId,
  repos,
}: {
  integrationId: string;
  repos: IntegrationRepos['repos'];
}) {
  const {selections, selectRepo} = useChecklistSelections();
  const scrollRef = useRef<HTMLDivElement>(null);
  const {paddingBottom, paddingTop, totalSize, virtualItems, virtualizer} =
    useVirtualRows({
      count: repos.length,
      getScrollElement: () => scrollRef.current,
      estimateSize: () => ESTIMATED_REPO_ROW_HEIGHT,
      getItemKey: index => repos[index]?.identifier ?? index,
      // A row touching the top of the scroll box gets its border clipped. Rows
      // already carry their spacing below, so only the top needs an inset.
      paddingStart: REPO_LIST_INSET,
    });

  return (
    // An empty box with only a max height measures 0px, so the virtualizer
    // would render no rows into it. Sizing it to the rows breaks that loop.
    <Container
      ref={scrollRef}
      height={`${Math.min(totalSize, REPO_LIST_MAX_HEIGHT)}px`}
      overflow="auto"
    >
      <Stack role="list" style={{paddingTop, paddingBottom}}>
        {virtualItems.map(virtualItem => {
          const repo = repos[virtualItem.index];
          if (!repo) {
            return null;
          }
          return (
            <Stack
              key={virtualItem.key}
              ref={virtualizer.measureElement}
              data-index={virtualItem.index}
              role="listitem"
              // Spacing lives inside the measured row, so offsets stay right.
              paddingBottom="xs"
            >
              <ArrowButton
                label={repo.identifier}
                isSelected={
                  selections.repo?.integrationId === integrationId &&
                  selections.repo.identifier === repo.identifier
                }
                onClick={() => selectRepo({integrationId, identifier: repo.identifier})}
              />
            </Stack>
          );
        })}
      </Stack>
    </Container>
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
    <Stack gap="md">
      {primaryProviders.map(provider => (
        <ArrowButton
          key={provider.key}
          label={provider.name}
          icon={getIntegrationIcon(provider.key)}
          isLarge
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
            <LargeOverlayTriggerButton {...triggerProps} size="md">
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
