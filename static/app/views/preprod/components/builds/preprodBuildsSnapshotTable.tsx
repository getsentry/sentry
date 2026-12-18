import type {ReactNode} from 'react';
import {IconCommit} from '@sentry/icons/commit';

import {Flex, Stack} from '@sentry/scraps/layout';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {InteractionStateLayer} from 'sentry/components/interactionStateLayer/interactionStateLayer';
import {TimeSince} from 'sentry/components/timeSince';
import {t} from 'sentry/locale';
import {SnapshotStatusBadge} from 'sentry/views/preprod/components/snapshotStatusBadge';
import type {
  BuildDetailsApiResponse,
  SnapshotComparisonState,
} from 'sentry/views/preprod/types/buildDetailsTypes';
import {getSnapshotPath} from 'sentry/views/preprod/utils/buildLinkUtils';

import {
  BuildsTableGrid,
  buildsTableColumns,
  FullRowLink,
} from './preprodBuildsTableStyles';

interface PreprodBuildsSnapshotTableProps {
  builds: BuildDetailsApiResponse[];
  organizationSlug: string;
  showProjectColumn: boolean;
  content?: ReactNode;
  onRowClick?: (build: BuildDetailsApiResponse) => void;
}

function ChangeCounts({
  added,
  removed,
  changed,
  unchanged,
  skipped,
  comparisonState,
}: {
  added: number;
  changed: number;
  comparisonState: SnapshotComparisonState | null | undefined;
  removed: number;
  skipped: number;
  unchanged: number;
}) {
  if (comparisonState !== 'success') {
    return <Text variant="muted">{'–'}</Text>;
  }
  if (added === 0 && removed === 0 && changed === 0 && skipped === 0) {
    return (
      <Text size="sm" variant="muted">
        {t('No changes')}
      </Text>
    );
  }
  const parts: string[] = [];
  if (added > 0) {
    parts.push(t('%s added', added));
  }
  if (removed > 0) {
    parts.push(t('%s removed', removed));
  }
  if (changed > 0) {
    parts.push(t('%s changed', changed));
  }
  if (unchanged > 0) {
    parts.push(t('%s unchanged', unchanged));
  }
  if (skipped > 0) {
    parts.push(t('%s skipped', skipped));
  }
  return (
    <Text size="sm" variant="muted">
      {parts.join(', ')}
    </Text>
  );
}

export function PreprodBuildsSnapshotTable({
  builds,
  content,
  onRowClick,
  organizationSlug,
  showProjectColumn,
}: PreprodBuildsSnapshotTableProps) {
  const rows = builds.map(build => {
    const linkUrl = getSnapshotPath({organizationSlug, snapshotId: build.id});
    const info = build.snapshot_comparison_info;
    const appId = build.app_info?.app_id;
    return (
      <Table.Row key={build.id}>
        <InteractionStateLayer as="td" />
        <Table.RowCell justify="start">
          <Stack gap="2xs">
            <Text bold>
              <FullRowLink to={linkUrl} onClick={() => onRowClick?.(build)}>
                {appId || t('Snapshot')}
              </FullRowLink>
            </Text>
            <Text size="sm" variant="muted">
              {t('%s images', info?.image_count ?? 0)}
            </Text>
          </Stack>
        </Table.RowCell>
        {showProjectColumn && (
          <Table.RowCell justify="start">
            <Text>{build.project_slug}</Text>
          </Table.RowCell>
        )}
        <Table.RowCell>
          <SnapshotStatusBadge
            comparisonState={info?.comparison_state}
            approvalStatus={info?.approval_status}
            errorMessage={info?.comparison_error_message}
          />
        </Table.RowCell>
        <Table.RowCell>
          <ChangeCounts
            added={info?.images_added ?? 0}
            removed={info?.images_removed ?? 0}
            changed={info?.images_changed ?? 0}
            unchanged={info?.images_unchanged ?? 0}
            skipped={info?.images_skipped ?? 0}
            comparisonState={info?.comparison_state}
          />
        </Table.RowCell>
        <Table.RowCell justify="start">
          <Stack gap="2xs">
            {build.vcs_info?.head_ref && (
              <Flex align="center" gap="xs">
                <Text size="sm" bold>
                  {build.vcs_info.head_ref}
                </Text>
                {build.vcs_info?.pr_number && (
                  <Text size="sm" variant="muted">
                    #{build.vcs_info.pr_number}
                  </Text>
                )}
              </Flex>
            )}
            <Flex align="center" gap="xs">
              <IconCommit size="xs" />
              <Text size="sm" variant="muted" monospace>
                {(build.vcs_info?.head_sha?.slice(0, 7) || '–').toUpperCase()}
              </Text>
            </Flex>
          </Stack>
        </Table.RowCell>
        <Table.RowCell>
          {build.app_info?.date_added ? (
            <TimeSince date={build.app_info.date_added} unitStyle="short" />
          ) : (
            '–'
          )}
        </Table.RowCell>
      </Table.Row>
    );
  });

  return (
    <BuildsTableGrid
      columns={buildsTableColumns(snapshotTableColumns, showProjectColumn)}
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('Snapshot')}</Table.HeaderCell>
          {showProjectColumn && <Table.HeaderCell>{t('Project')}</Table.HeaderCell>}
          <Table.HeaderCell>{t('Status')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Changes')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Branch')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Created')}</Table.HeaderCell>
        </Table.HeaderRow>
      }
    >
      {content ?? rows}
    </BuildsTableGrid>
  );
}

const snapshotTableColumns: TableColumnConfig[] = [
  {key: 'snapshot', width: 'minmax(200px, 2fr)'},
  {key: 'project', width: 'minmax(100px, 1fr)'},
  {key: 'status', width: 'minmax(100px, 1fr)'},
  {key: 'changes', width: 'minmax(100px, 140px)'},
  {key: 'branch', width: 'minmax(180px, 2fr)'},
  {key: 'created', width: 'minmax(80px, 120px)'},
];
