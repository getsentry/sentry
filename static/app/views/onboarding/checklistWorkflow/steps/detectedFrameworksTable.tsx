import {IconArrow} from '@sentry/icons/arrow';
import {IconBroadcast} from '@sentry/icons/broadcast';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {PlatformIcon} from 'platformicons';

import {Tag} from '@sentry/scraps/badge';
import {Flex, Stack} from '@sentry/scraps/layout';
import {StatusIndicator} from '@sentry/scraps/statusIndicator';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {Placeholder} from 'sentry/components/placeholder';
import {platforms} from 'sentry/data/platforms';
import {t, tct, tn} from 'sentry/locale';
import type {PlatformKey} from 'sentry/types/platform';
import type {DetectedPlatform} from 'sentry/views/onboarding/checklistWorkflow/useChecklistScmData';

import {onActivateKey, ProviderHeaderCell, RowToggle} from './repoPickerTable';

const COLUMNS: TableColumnConfig[] = [{key: 'name', width: 'minmax(0, 1fr)'}];
const PLACEHOLDER_ROWS = 3;

interface DetectedRow {
  /**
   * Null when the scan did not say where it found the framework.
   */
  path: string | null;
  platform: PlatformKey;
}

/**
 * One row for each folder a framework was found in, ordered by folder so a
 * monorepo reads like its layout.
 */
function getRows(detected: DetectedPlatform[]): DetectedRow[] {
  const withPaths = detected.flatMap(item =>
    (item.paths ?? []).map(path => ({path, platform: item.platform}))
  );
  const withoutPaths = detected
    .filter(item => !item.paths?.length)
    .map(item => ({path: null, platform: item.platform}));
  return [...withPaths.toSorted((a, b) => a.path.localeCompare(b.path)), ...withoutPaths];
}

interface DetectedFrameworksTableProps {
  /**
   * Null while the repo is scanned.
   */
  detected: DetectedPlatform[] | null;
  onPick: (platform: PlatformKey) => void;
  repoIdentifier: string;
  selectedPlatform: PlatformKey | null;
}

export function DetectedFrameworksTable({
  detected,
  onPick,
  repoIdentifier,
  selectedPlatform,
}: DetectedFrameworksTableProps) {
  return (
    <Table
      aria-label={t('Frameworks detected in %s', repoIdentifier)}
      aria-busy={detected === null}
      columns={COLUMNS}
      customSections
    >
      <Table.Head>
        <Table.HeaderRow>
          <ProviderHeaderCell>
            <Flex align="center" justify="between" gap="sm" flexGrow={1}>
              <Flex align="center" gap="sm">
                <IconBroadcast size="sm" variant="muted" aria-hidden />
                <Text variant="muted">
                  {tct('Detected from [repo]', {
                    repo: (
                      <Text as="span" bold variant="primary">
                        {repoIdentifier}
                      </Text>
                    ),
                  })}
                </Text>
              </Flex>
              {detected === null ? (
                <Tag variant="muted" icon={<StatusIndicator variant="accent" />}>
                  {t('Scanning')}
                </Tag>
              ) : (
                <Tag variant="muted">
                  {tn('%s framework', '%s frameworks', detected.length)}
                </Tag>
              )}
            </Flex>
          </ProviderHeaderCell>
        </Table.HeaderRow>
      </Table.Head>
      <Table.Body>
        {detected === null
          ? Array.from({length: PLACEHOLDER_ROWS}, (_, index) => (
              <PlaceholderRow key={index} />
            ))
          : getRows(detected).map(row => (
              <FrameworkRow
                key={`${row.platform}:${row.path}`}
                row={row}
                isSelected={row.platform === selectedPlatform}
                onPick={onPick}
              />
            ))}
      </Table.Body>
    </Table>
  );
}

function FrameworkRow({
  isSelected,
  onPick,
  row,
}: {
  isSelected: boolean;
  onPick: (platform: PlatformKey) => void;
  row: DetectedRow;
}) {
  const name = platforms.find(p => p.id === row.platform)?.name ?? row.platform;
  const folder = row.path === '' ? t('Repository root') : row.path;
  const pick = () => onPick(row.platform);

  return (
    <Table.Row>
      <Table.FullWidthCell>
        <RowToggle
          role="button"
          tabIndex={0}
          aria-label={folder === null ? name : t('%s in %s', name, folder)}
          aria-current={isSelected ? 'true' : undefined}
          onClick={pick}
          onKeyDown={event => onActivateKey(event, pick)}
          align="center"
          justify="between"
          gap="md"
          padding="lg xl"
        >
          <Flex align="center" gap="md" minWidth={0}>
            <PlatformIcon platform={row.platform} size={24} format="lg" alt="" />
            {folder === null ? (
              <Text bold>{name}</Text>
            ) : (
              <Stack gap="2xs" minWidth={0}>
                <Text bold monospace ellipsis>
                  {folder}
                </Text>
                <Text size="sm" variant="muted">
                  {name}
                </Text>
              </Stack>
            )}
          </Flex>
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

// Rows of the same height as the folder rows, so the table does not jump when
// the scan finishes.
function PlaceholderRow() {
  return (
    <Table.Row>
      <Table.FullWidthCell>
        <Flex align="center" gap="md" padding="lg xl">
          <Placeholder width="24px" height="24px" />
          <Stack gap="2xs">
            <Placeholder width="160px" height="15px" />
            <Placeholder width="72px" height="14px" />
          </Stack>
        </Flex>
      </Table.FullWidthCell>
    </Table.Row>
  );
}
