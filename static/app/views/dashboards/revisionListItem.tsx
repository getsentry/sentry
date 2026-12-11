import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {IconGraph} from '@sentry/icons/graph';

import {UserAvatar} from '@sentry/scraps/avatar';
import {Tag} from '@sentry/scraps/badge';
import {DateTime} from '@sentry/scraps/dateTime';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import type {TagVariant} from '@sentry/scraps/theme';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import type {User} from 'sentry/types/user';
import {useProjects} from 'sentry/utils/useProjects';

import type {DashboardRevision} from './hooks/useDashboardRevisions';
import {useDashboardRevisionDetails} from './hooks/useDashboardRevisions';
import {DISPLAY_TYPE_ICONS} from './widgetBuilder/components/typeSelector';
import type {WidgetChange} from './dashboardRevisionsDiff';
import {diffFilters, diffWidgets, formatProjectIds} from './dashboardRevisionsDiff';
import type {DashboardDetails} from './types';

interface RevisionListItemProps {
  baseRevisionId: string | null;
  createdBy: DashboardRevision['createdBy'];
  dashboardId: string;
  dateCreated: string | null;
  isSelected: boolean;
  onSelect: () => void;
  revisionSource: DashboardRevision['source'];
  baseSnapshotOverride?: DashboardDetails;
  isCurrentVersion?: boolean;
  revisionId?: string;
  snapshotOverride?: DashboardDetails;
}

function formatRevisionSource(source: DashboardRevision['source']): string {
  if (source === 'pre-restore') {
    return t('Revert Dashboard');
  }
  if (source === 'edit-with-agent') {
    return t('Edit with Seer');
  }
  if (source === 'edit-with-mcp') {
    return t('Edit via MCP');
  }
  if (source === 'edit-with-api') {
    return t('Edit via API');
  }
  return t('Edit');
}

const EMPTY_SNAPSHOT: DashboardDetails = {
  id: '',
  title: '',
  dateCreated: '',
  widgets: [],
  filters: {},
  projects: undefined,
};

export function RevisionListItem({
  isCurrentVersion,
  isSelected,
  onSelect,
  revisionSource,
  createdBy,
  dateCreated,
  dashboardId,
  baseRevisionId,
  revisionId,
  snapshotOverride,
  baseSnapshotOverride,
}: RevisionListItemProps) {
  const {
    data: fetchedSnapshot,
    isPending: isSnapshotPending,
    isError: isSnapshotError,
  } = useDashboardRevisionDetails({
    dashboardId,
    revisionId: snapshotOverride ? null : (revisionId ?? null),
  });

  const {
    data: fetchedBaseSnapshot,
    isPending: isBasePending,
    isError: isBaseFetchError,
  } = useDashboardRevisionDetails({
    dashboardId,
    revisionId: baseSnapshotOverride ? null : baseRevisionId,
  });

  const snapshot = snapshotOverride ?? fetchedSnapshot;
  const baseSnapshot = baseSnapshotOverride ?? fetchedBaseSnapshot;
  const isSnapshotLoading = !snapshotOverride && isSnapshotPending;
  const isBaseLoading = !baseSnapshotOverride && baseRevisionId !== null && isBasePending;
  const isAnyLoading = isSnapshotLoading || isBaseLoading;
  const isBaseError =
    !baseSnapshotOverride && baseRevisionId !== null && isBaseFetchError;
  const isError = (!snapshotOverride && isSnapshotError) || isBaseError;

  const userForAvatar = createdBy
    ? ({...createdBy, ip_address: '', username: createdBy.email} as User)
    : null;

  return (
    <RevisionItem $isSelected={isSelected} onClick={onSelect}>
      <Flex align="start" gap="md">
        <RadioInput
          type="radio"
          name="revision-selection"
          checked={isSelected}
          onChange={onSelect}
          onClick={e => e.stopPropagation()}
          aria-label={
            isCurrentVersion
              ? t('Select Current Version')
              : formatRevisionSource(revisionSource)
          }
        />
        <Stack gap="md" style={{flex: 1, minWidth: 0}}>
          <Stack gap="xs">
            {isCurrentVersion ? (
              <Text bold size="sm" variant="accent">
                {t('Current Version')}
              </Text>
            ) : (
              <Text bold size="sm">
                {formatRevisionSource(revisionSource)}
              </Text>
            )}
            {dateCreated && <DateTime date={dateCreated} showTimezone />}
            <Flex align="center" gap="xs">
              {userForAvatar && <UserAvatar user={userForAvatar} size={16} />}
              <Text size="sm" variant="muted">
                {createdBy ? createdBy.name || createdBy.email : t('Unknown')}
              </Text>
            </Flex>
          </Stack>

          <RevisionDiffBody
            isLoading={isAnyLoading}
            isError={isError}
            snapshot={snapshot}
            baseRevisionId={baseRevisionId}
            baseSnapshot={baseSnapshot}
          />
        </Stack>
      </Flex>
    </RevisionItem>
  );
}

export function RevisionDiffBody({
  isLoading,
  isError,
  snapshot,
  baseRevisionId,
  baseSnapshot,
}: {
  baseRevisionId: string | null;
  baseSnapshot: DashboardDetails | undefined;
  isError: boolean;
  isLoading: boolean;
  snapshot: DashboardDetails | undefined;
}) {
  if (isLoading) {
    return <LoadingIndicator />;
  }
  if (isError) {
    return (
      <Text size="sm" variant="muted">
        {t('Failed to load revision preview.')}
      </Text>
    );
  }
  if (!snapshot) {
    return null;
  }
  if (baseRevisionId === null) {
    return (
      <Text size="sm" variant="muted">
        {t('This is the oldest revision — no previous state to compare against.')}
      </Text>
    );
  }
  const base = baseSnapshot ?? EMPTY_SNAPSHOT;
  return (
    <Stack gap="xl">
      <FilterDiffSection base={base} snapshot={snapshot} />
      <WidgetDiffSection widgetChanges={diffWidgets(base, snapshot)} />
    </Stack>
  );
}

function FilterDiffSection({
  base,
  snapshot,
}: {
  base: DashboardDetails;
  snapshot: DashboardDetails;
}) {
  const {projects: allProjects} = useProjects();

  const resolveProjectIds = (ids: number[] | undefined) =>
    formatProjectIds(ids, id => allProjects.find(p => parseInt(p.id, 10) === id)?.slug);

  const changes = diffFilters(base, snapshot, resolveProjectIds);

  if (!changes.length) {
    return null;
  }

  return (
    <Stack gap="xs">
      {changes.map(({label, before, after}) => (
        <Grid key={label} columns="90px 1fr" gap="sm" align="baseline">
          <Text size="sm" variant="muted">
            {label}
          </Text>
          <Flex align="center" gap="xs" wrap="wrap">
            <Text
              as="span"
              size="sm"
              variant="danger"
              strikethrough
              monospace
              wordBreak="break-all"
            >
              {before}
            </Text>
            <Text size="sm" variant="muted">
              {'→'}
            </Text>
            <Text as="span" size="sm" variant="success" monospace wordBreak="break-all">
              {after}
            </Text>
          </Flex>
        </Grid>
      ))}
    </Stack>
  );
}

function WidgetDiffSection({widgetChanges}: {widgetChanges: WidgetChange[]}) {
  return (
    <Stack gap="xs">
      {widgetChanges.length === 0 && (
        <Text size="sm" variant="muted">
          {t('No widget changes in this revision.')}
        </Text>
      )}
      {widgetChanges.map((change, i) => (
        <WidgetDiffCard key={i} change={change} />
      ))}
    </Stack>
  );
}

function WidgetDiffCard({change}: {change: WidgetChange}) {
  const theme = useTheme();
  const {status, widget} = change;
  const fields = status === 'modified' ? change.fields : undefined;
  const layoutChanged = status === 'modified' ? change.layoutChanged : false;

  const STATUS_MAP: Record<WidgetChange['status'], {label: string; variant: TagVariant}> =
    {
      added: {label: t('Added'), variant: 'success'},
      removed: {label: t('Removed'), variant: 'danger'},
      modified: {label: t('Modified'), variant: 'warning'},
    };

  const {label: statusLabel, variant: tagVariant} = STATUS_MAP[status];

  return (
    <Stack gap="sm" borderColor="secondary" radius="sm" padding="md">
      <Flex align="center" justify="between" gap="sm">
        <Flex align="center" gap="xs" style={{minWidth: 0}}>
          <Flex
            align="center"
            flexShrink={0}
            style={{color: theme.tokens.content.secondary}}
          >
            {DISPLAY_TYPE_ICONS[widget.displayType] ?? <IconGraph />}
          </Flex>
          <Text
            bold
            size="sm"
            style={{overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap'}}
          >
            {widget.title || t('(untitled)')}
          </Text>
        </Flex>
        <Tag variant={tagVariant}>{statusLabel}</Tag>
      </Flex>
      {fields?.map(({field, before, after}) => (
        <Grid key={field} columns="90px 1fr" gap="sm" align="baseline">
          <Text size="sm" variant="muted">
            {field}
          </Text>
          <Flex align="center" gap="xs" wrap="wrap">
            <Text
              as="span"
              size="sm"
              variant="danger"
              strikethrough
              monospace
              wordBreak="break-all"
            >
              {before}
            </Text>
            <Text size="sm" variant="muted">
              {'→'}
            </Text>
            <Text as="span" size="sm" variant="success" monospace wordBreak="break-all">
              {after}
            </Text>
          </Flex>
        </Grid>
      ))}
      {layoutChanged && (
        <Text size="sm" variant="muted">
          {t('Layout position or size changed')}
        </Text>
      )}
    </Stack>
  );
}

const RevisionItem = styled('div')<{$isSelected: boolean}>`
  display: flex;
  flex-direction: column;
  gap: ${p => p.theme.space.md};
  padding: ${p => p.theme.space.lg} ${p => p.theme.space.md};
  border-bottom: 1px solid ${p => p.theme.tokens.border.secondary};
  cursor: pointer;
  transition: background 100ms ease;
  background: ${p =>
    p.$isSelected
      ? p.theme.tokens.interactive.transparent.accent.selected.background.rest
      : 'transparent'};

  &:hover {
    background: ${p =>
      p.$isSelected
        ? p.theme.tokens.interactive.transparent.accent.selected.background.hover
        : p.theme.tokens.background.secondary};
  }

  &:last-child {
    border-bottom: none;
  }
`;

const RadioInput = styled('input')`
  flex-shrink: 0;
  margin-top: ${p => p.theme.space['2xs']};
  cursor: pointer;
  accent-color: ${p => p.theme.tokens.graphics.accent.vibrant};
`;
