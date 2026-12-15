import {useRef, useState, type ReactNode} from 'react';
import styled from '@emotion/styled';
import {IconArrow} from '@sentry/icons/arrow';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconSearch} from '@sentry/icons/search';

import {Button} from '@sentry/scraps/button';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {InputGroup} from '@sentry/scraps/input';
import {Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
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

// Accounts can share thousands of repos, so each account's table scrolls
// inside a fixed height and only renders the rows in view.
const REPO_TABLE_MAX_HEIGHT = 400;
const ESTIMATED_REPO_ROW_HEIGHT = 45;
// A search box is noise for a list that fits without scrolling.
const SEARCH_MIN_REPO_COUNT = 8;

const REPO_COLUMNS: TableColumnConfig[] = [{key: 'name', width: 'minmax(0, 1fr)'}];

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

function ConnectedAccount({entry}: {entry: IntegrationRepos}) {
  const [query, setQuery] = useState('');
  const {integration, repos} = entry;

  const search = query.trim().toLowerCase();
  const matches = search
    ? repos.filter(repo => repo.identifier.toLowerCase().includes(search))
    : repos;

  return (
    <Stack as="section" aria-label={integration.name} gap="md">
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
      <RepoTable entry={entry} repos={matches} isFiltered={search !== ''} />
    </Stack>
  );
}

function RepoTable({
  entry,
  isFiltered,
  repos,
}: {
  entry: IntegrationRepos;
  isFiltered: boolean;
  repos: IntegrationRepos['repos'];
}) {
  const {selections, selectRepo} = useChecklistSelections();
  const tableRef = useRef<HTMLTableElement>(null);
  const {integration} = entry;
  const {paddingBottom, paddingTop, virtualItems, virtualizer} = useVirtualRows({
    count: repos.length,
    getScrollElement: () => tableRef.current,
    estimateSize: () => ESTIMATED_REPO_ROW_HEIGHT,
    getItemKey: index => repos[index]?.identifier ?? index,
  });

  return (
    <Table
      ref={tableRef}
      aria-label={t('Repositories in %s', integration.name)}
      columns={REPO_COLUMNS}
      customSections
      maxHeight={`${REPO_TABLE_MAX_HEIGHT}px`}
      scrollable
    >
      <Table.Head sticky>
        <Table.HeaderRow>
          <AccountHeaderCell>
            <Flex align="center" gap="sm">
              {getIntegrationIcon(integration.provider.key)}
              <Text bold>{integration.name}</Text>
              <Text variant="muted">{integration.provider.name}</Text>
            </Flex>
            {entry.repos.length > 0 ? (
              <Text variant="muted">{t('%s repos', entry.repos.length)}</Text>
            ) : null}
          </AccountHeaderCell>
        </Table.HeaderRow>
      </Table.Head>
      <Table.Body style={{paddingTop, paddingBottom}}>
        {entry.isPending ? (
          <Table.Loading />
        ) : entry.isError ? (
          <Table.Error
            message={t('Failed to load repos exposed by %s', integration.name)}
          />
        ) : repos.length === 0 ? (
          <Table.Empty>
            {isFiltered
              ? t('No repositories match.')
              : t('%s does not give Sentry access to any repos yet.', integration.name)}
          </Table.Empty>
        ) : (
          virtualItems.map(virtualItem => {
            const repo = repos[virtualItem.index];
            if (!repo) {
              return null;
            }
            const isSelected =
              selections.repo?.integrationId === integration.id &&
              selections.repo.identifier === repo.identifier;
            return (
              <Table.Row
                key={virtualItem.key}
                ref={virtualizer.measureElement}
                data-index={virtualItem.index}
              >
                <Table.RowCell padding="0">
                  <RepoPickButton
                    variant="transparent"
                    aria-current={isSelected ? 'true' : undefined}
                    onClick={() =>
                      selectRepo({
                        integrationId: integration.id,
                        identifier: repo.identifier,
                      })
                    }
                  >
                    <Flex flexGrow={1} justify="between" align="center" gap="md">
                      <Text bold={false} align="left" ellipsis>
                        {repo.identifier}
                      </Text>
                      <Flex align="center" gap="md">
                        {isSelected ? <IconCheckmark variant="accent" /> : null}
                        <IconArrow direction="right" variant="muted" />
                      </Flex>
                    </Flex>
                  </RepoPickButton>
                </Table.RowCell>
              </Table.Row>
            );
          })
        )}
      </Table.Body>
    </Table>
  );
}

const AccountHeaderCell = styled(Table.CustomHeaderCell)`
  align-items: center;
  justify-content: space-between;
  gap: ${p => p.theme.space.sm};
  padding: 0 ${p => p.theme.space.xl};
  font-weight: ${p => p.theme.font.weight.sans.regular};
`;

// The whole row picks the repo, so the button fills its cell and drops the
// rounded corners that would make it read as a button inside the row.
const RepoPickButton = styled(Button)`
  width: 100%;
  height: auto;
  border-radius: 0;
  padding: ${p => p.theme.space.lg} ${p => p.theme.space.xl};

  /* Transparent buttons keep their label at its own width, but the name and
     the arrow sit at opposite ends of the row. */
  && > [data-button-label] {
    flex: 1;
  }
`;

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
