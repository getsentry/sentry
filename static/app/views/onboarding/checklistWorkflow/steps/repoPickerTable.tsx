import {useCallback, useMemo, useRef, useState} from 'react';
import styled from '@emotion/styled';
import {IconArrow} from '@sentry/icons/arrow';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconChevron} from '@sentry/icons/chevron';
import {IconRefresh} from '@sentry/icons/refresh';
import type {FuseResultMatch} from 'fuse.js/basic';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {InfoTip} from '@sentry/scraps/info';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {StatusIndicator} from '@sentry/scraps/statusIndicator';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';
import {useVirtualRows} from '@sentry/scraps/useVirtualRows';

import {t, tct, tn} from 'sentry/locale';
import type {IntegrationProvider, IntegrationRepository} from 'sentry/types/integrations';
import {useFuzzySearch} from 'sentry/utils/fuzzySearch';
import {highlightFuseMatches} from 'sentry/utils/highlightFuseMatches';
import {getIntegrationIcon} from 'sentry/utils/integrationUtil';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {
  IntegrationRepos,
  RepoSelection,
} from 'sentry/views/onboarding/checklistWorkflow/useChecklistScmData';

// The table follows the one on the settings repos page, without its projects
// column and integration actions: onboarding only picks a repo.

const TABLE_MAX_HEIGHT = 400;
const ESTIMATED_ROW_HEIGHT = 49;

const COLUMNS: TableColumnConfig[] = [{key: 'name', width: 'minmax(0, 1fr)'}];

// Allows about one typo per five characters, matched anywhere in the name.
// Looser thresholds match most repos in orgs that share an owner prefix.
const FUSE_OPTIONS = {
  keys: ['identifier'],
  minMatchCharLength: 1,
  threshold: 0.1,
  ignoreLocation: true,
};

/**
 * Fuse match results keyed by repo identifier. Undefined when there is no
 * query, which means nothing is filtered.
 */
export type RepoMatches = Record<string, readonly FuseResultMatch[]>;

export function useRepoSearch(
  repos: IntegrationRepository[],
  query: string
): RepoMatches | undefined {
  const fuse = useFuzzySearch(repos, FUSE_OPTIONS);

  return useMemo(() => {
    if (!query || !fuse) {
      return;
    }

    const matches: RepoMatches = {};
    for (const result of fuse.search(query)) {
      if (result.matches) {
        matches[result.item.identifier] = result.matches;
      }
    }
    return matches;
  }, [fuse, query]);
}

interface RepoPickerTableProps {
  /**
   * The accounts connected through this provider.
   */
  installations: IntegrationRepos[];
  onPick: (repo: RepoSelection) => void;
  provider: IntegrationProvider;
  repoMatches: RepoMatches | undefined;
  selection: RepoSelection | null;
}

export function RepoPickerTable({installations, ...rest}: RepoPickerTableProps) {
  const soleInstallation = installations.length === 1 ? installations[0] : undefined;

  if (soleInstallation) {
    return <SingleInstallTable installation={soleInstallation} {...rest} />;
  }

  return <MultiInstallTable installations={installations} {...rest} />;
}

type TableItem =
  | {
      expanded: boolean;
      installation: IntegrationRepos;
      key: string;
      onToggle: () => void;
      type: 'installation';
    }
  | {
      installation: IntegrationRepos;
      key: string;
      repo: IntegrationRepository;
      type: 'repo';
    }
  | {installation: IntegrationRepos; key: string; type: 'empty'};

function getRepoItems(
  installation: IntegrationRepos,
  repoMatches: RepoMatches | undefined
): TableItem[] {
  const id = installation.integration.id;
  const visibleRepos = (
    repoMatches === undefined
      ? installation.repos
      : installation.repos.filter(repo => repoMatches[repo.identifier])
  ).toSorted((a, b) => a.identifier.localeCompare(b.identifier));

  if (visibleRepos.length === 0) {
    return [{type: 'empty', key: `${id}:empty`, installation}];
  }

  return visibleRepos.map(repo => ({
    type: 'repo',
    key: `${id}:repo:${repo.identifier}`,
    installation,
    repo,
  }));
}

/**
 * Tracks which accounts are expanded. They start expanded, since picking a
 * repo is the point of this page.
 */
function useCollapsedInstallations() {
  const [collapsedIds, setCollapsedIds] = useState<ReadonlySet<string>>(() => new Set());

  const toggle = useCallback(
    (id: string) =>
      setCollapsedIds(prev => {
        const next = new Set(prev);
        if (next.has(id)) {
          next.delete(id);
        } else {
          next.add(id);
        }
        return next;
      }),
    []
  );

  return {collapsedIds, toggle};
}

function useVirtualTableRows(items: TableItem[]) {
  const tableRef = useRef<HTMLTableElement>(null);

  const getItemKey = useCallback((index: number) => items[index]?.key ?? index, [items]);

  const {paddingBottom, paddingTop, virtualItems, virtualizer} = useVirtualRows({
    count: items.length,
    getScrollElement: () => tableRef.current,
    estimateSize: () => ESTIMATED_ROW_HEIGHT,
    overscan: 6,
    getItemKey,
  });

  return {
    measureElement: virtualizer.measureElement,
    paddingBottom,
    paddingTop,
    tableRef,
    virtualItems,
  };
}

interface RowContext {
  onPick: (repo: RepoSelection) => void;
  repoMatches: RepoMatches | undefined;
  selection: RepoSelection | null;
}

function TableShell({
  children,
  header,
  paddingBottom,
  paddingTop,
  provider,
  tableRef,
}: {
  children: React.ReactNode;
  header: React.ReactNode;
  paddingBottom: number;
  paddingTop: number;
  provider: IntegrationProvider;
  tableRef: React.Ref<HTMLTableElement>;
}) {
  return (
    <Table
      aria-label={provider.name}
      columns={COLUMNS}
      customSections
      maxHeight={`${TABLE_MAX_HEIGHT}px`}
      ref={tableRef}
      scrollable
    >
      <Table.Head sticky>
        <Table.HeaderRow>
          <ProviderHeaderCell>{header}</ProviderHeaderCell>
        </Table.HeaderRow>
      </Table.Head>
      <Table.Body style={{paddingBottom, paddingTop}}>{children}</Table.Body>
    </Table>
  );
}

function SingleInstallTable({
  installation,
  provider,
  ...context
}: Omit<RepoPickerTableProps, 'installations'> & {installation: IntegrationRepos}) {
  const items = useMemo(
    () => getRepoItems(installation, context.repoMatches),
    [installation, context.repoMatches]
  );

  const {measureElement, paddingBottom, paddingTop, tableRef, virtualItems} =
    useVirtualTableRows(items);

  return (
    <TableShell
      provider={provider}
      tableRef={tableRef}
      paddingTop={paddingTop}
      paddingBottom={paddingBottom}
      header={
        <Flex align="center" justify="between" gap="sm" flexGrow={1}>
          <Flex align="center" gap="sm">
            {getIntegrationIcon(provider.key, 'sm')}
            <Text bold>{provider.name}</Text>
            <Text variant="muted">/</Text>
            <IntegrationSummary installation={installation} />
          </Flex>
          <RepoCountTag installation={installation} />
        </Flex>
      }
    >
      {virtualItems.map(virtualItem => {
        const item = items[virtualItem.index];
        return item ? (
          <TableItemRow
            key={virtualItem.key}
            index={virtualItem.index}
            item={item}
            measureElement={measureElement}
            {...context}
          />
        ) : null;
      })}
    </TableShell>
  );
}

function MultiInstallTable({installations, provider, ...context}: RepoPickerTableProps) {
  const {collapsedIds, toggle} = useCollapsedInstallations();
  const {repoMatches} = context;

  const items = useMemo(
    () =>
      installations.flatMap<TableItem>(installation => {
        const id = installation.integration.id;
        const hasSearchHits =
          repoMatches !== undefined &&
          installation.repos.some(repo => repoMatches[repo.identifier]);
        const expanded = hasSearchHits || !collapsedIds.has(id);
        const row: TableItem = {
          type: 'installation',
          key: `${id}:installation`,
          installation,
          expanded,
          onToggle: () => toggle(id),
        };

        return expanded ? [row, ...getRepoItems(installation, repoMatches)] : [row];
      }),
    [installations, collapsedIds, toggle, repoMatches]
  );

  const {measureElement, paddingBottom, paddingTop, tableRef, virtualItems} =
    useVirtualTableRows(items);

  return (
    <TableShell
      provider={provider}
      tableRef={tableRef}
      paddingTop={paddingTop}
      paddingBottom={paddingBottom}
      header={
        <Flex align="center" gap="sm">
          {getIntegrationIcon(provider.key, 'sm')}
          <Text bold>{provider.name}</Text>
        </Flex>
      }
    >
      {virtualItems.map(virtualItem => {
        const item = items[virtualItem.index];
        return item ? (
          <TableItemRow
            key={virtualItem.key}
            index={virtualItem.index}
            item={item}
            measureElement={measureElement}
            nested
            {...context}
          />
        ) : null;
      })}
    </TableShell>
  );
}

interface TableRowProps {
  'data-index': number;
  ref: React.Ref<HTMLTableRowElement>;
}

function TableItemRow({
  index,
  item,
  measureElement,
  nested,
  ...context
}: RowContext & {
  index: number;
  item: TableItem;
  measureElement: (element: Element | null) => void;
  nested?: boolean;
}) {
  const rowProps = {'data-index': index, ref: measureElement};

  switch (item.type) {
    case 'installation':
      return (
        <InstallationRow
          {...rowProps}
          expanded={item.expanded}
          installation={item.installation}
          onToggle={item.onToggle}
        />
      );
    case 'repo':
      return (
        <RepoRow
          {...rowProps}
          {...context}
          installation={item.installation}
          nested={nested}
          repo={item.repo}
        />
      );
    case 'empty':
      return (
        <EmptyRow
          {...rowProps}
          installation={item.installation}
          repoMatches={context.repoMatches}
        />
      );
    default:
      return null;
  }
}

/**
 * Rows act as buttons for their whole width, like the settings page's
 * account rows, so a click anywhere on the row counts.
 */
export function onActivateKey(
  event: React.KeyboardEvent<HTMLElement>,
  action: () => void
) {
  if (event.target !== event.currentTarget) {
    return;
  }
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault();
    action();
  }
}

function InstallationRow({
  installation,
  expanded,
  onToggle,
  ...rowProps
}: TableRowProps & {
  expanded: boolean;
  installation: IntegrationRepos;
  onToggle: () => void;
}) {
  return (
    <Table.Row {...rowProps}>
      <Table.FullWidthCell>
        <RowToggle
          role="button"
          tabIndex={0}
          aria-label={installation.integration.name}
          aria-expanded={expanded}
          onClick={onToggle}
          onKeyDown={event => onActivateKey(event, onToggle)}
          align="center"
          justify="between"
          gap="md"
          padding="lg xl"
        >
          <Flex align="center" gap="md">
            <IconChevron direction={expanded ? 'down' : 'right'} />
            <Flex align="center" gap="sm">
              <IntegrationSummary installation={installation} />
            </Flex>
          </Flex>
          <RepoCountTag installation={installation} />
        </RowToggle>
      </Table.FullWidthCell>
    </Table.Row>
  );
}

function RepoCountTag({installation}: {installation: IntegrationRepos}) {
  // The count is unknown when the list failed to load.
  if (installation.isError) {
    return <Tag variant="muted">{t('No access')}</Tag>;
  }

  return (
    <Tag
      variant="muted"
      icon={installation.isPending ? <StatusIndicator variant="accent" /> : undefined}
    >
      <Text as="span" tabular>
        {tn('%s repository', '%s repositories', installation.repos.length)}
      </Text>
    </Tag>
  );
}

function IntegrationSummary({installation}: {installation: IntegrationRepos}) {
  const {integration} = installation;
  return (
    <Flex align="center" gap="sm">
      {getIntegrationIcon(integration.provider.key, 'sm')}
      <Text bold>{integration.name}</Text>
    </Flex>
  );
}

function RepoRow({
  installation,
  nested,
  onPick,
  repo,
  repoMatches,
  selection,
  ...rowProps
}: TableRowProps &
  RowContext & {
    installation: IntegrationRepos;
    repo: IntegrationRepository;
    nested?: boolean;
  }) {
  const integrationId = installation.integration.id;
  const nameMatch = repoMatches?.[repo.identifier]?.find(m => m.key === 'identifier');
  const isSelected =
    selection?.integrationId === integrationId &&
    selection.identifier === repo.identifier;
  const pick = () => onPick({integrationId, identifier: repo.identifier});

  return (
    <Table.Row {...rowProps}>
      <Table.FullWidthCell>
        <RowToggle
          role="button"
          tabIndex={0}
          aria-label={repo.identifier}
          aria-current={isSelected ? 'true' : undefined}
          onClick={pick}
          onKeyDown={event => onActivateKey(event, pick)}
          align="center"
          justify="between"
          gap="sm"
          padding="lg xl"
          paddingLeft={nested ? '3xl' : 'xl'}
        >
          <Text wordBreak="break-word">
            {nameMatch ? highlightFuseMatches(nameMatch, HighlightMark) : repo.identifier}
          </Text>
          {/* Picking a repo moves on to the next step, like the provider
              buttons that also end in an arrow. */}
          {isSelected ? (
            <IconCheckmark variant="accent" />
          ) : (
            <IconArrow direction="right" variant="muted" />
          )}
        </RowToggle>
      </Table.FullWidthCell>
    </Table.Row>
  );
}

function EmptyRow({
  installation,
  repoMatches,
  ...rowProps
}: TableRowProps & {
  installation: IntegrationRepos;
  repoMatches: RepoMatches | undefined;
}) {
  return (
    <Table.Row {...rowProps}>
      <Table.RowCell column="1 / -1" justify="center">
        {installation.isPending ? (
          <Flex align="center" gap="sm">
            <StatusIndicator variant="accent" />
            <Text variant="muted">{t('Loading repositories')}</Text>
          </Flex>
        ) : installation.isError ? (
          <LoadError installation={installation} />
        ) : repoMatches !== undefined && installation.repos.length > 0 ? (
          <Text variant="muted">{t('No repositories match your search')}</Text>
        ) : (
          <Text variant="muted">{t('This account has no repositories yet.')}</Text>
        )}
      </Table.RowCell>
    </Table.Row>
  );
}

function LoadError({installation}: {installation: IntegrationRepos}) {
  const organization = useOrganization();
  const {integration} = installation;

  // Not an error for the user: setup works without code, only less of it is
  // done for them.
  return (
    <Stack align="center" gap="md" padding="md 0">
      <Flex align="center" gap="xs">
        <Text align="center">
          {t(
            'Sentry has lost access to this account, so it cannot use these repos to set up the SDK in the next step.'
          )}
        </Text>
        {installation.errorDetail ? <InfoTip title={installation.errorDetail} /> : null}
      </Flex>
      <Text variant="muted" align="center">
        {tct('Reconnect it in [link:its settings], or continue without code.', {
          link: (
            <Link
              to={`/settings/${organization.slug}/integrations/${integration.provider.key}/${integration.id}/`}
            />
          ),
        })}
      </Text>
      <Button size="xs" icon={<IconRefresh />} onClick={installation.refetch}>
        {t('Try again')}
      </Button>
    </Stack>
  );
}

export const ProviderHeaderCell = styled(Table.CustomHeaderCell)`
  grid-column: 1 / -1;
  align-items: center;
  justify-content: space-between;
  gap: ${p => p.theme.space.sm};
  padding: 0 ${p => p.theme.space.xl};
  font-weight: ${p => p.theme.font.weight.sans.regular};
`;

export const RowToggle = styled(Flex)`
  cursor: pointer;

  &:hover {
    background: ${p => p.theme.tokens.background.secondary};
  }

  &:focus-visible {
    outline: 2px solid ${p => p.theme.tokens.focus.default};
    outline-offset: -2px;
  }
`;

const HighlightMark = styled('mark')`
  background-color: ${p => p.theme.tokens.background.transparent.warning.muted};
  color: inherit;
  border-radius: ${p => p.theme.radius.xs};
`;
