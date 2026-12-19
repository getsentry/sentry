import {IconBroadcast} from '@sentry/icons/broadcast';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconChevron} from '@sentry/icons/chevron';
import {PlatformIcon} from 'platformicons';

import {Tag} from '@sentry/scraps/badge';
import {InlineCode} from '@sentry/scraps/code';
import {Flex, Stack} from '@sentry/scraps/layout';
import {StatusIndicator} from '@sentry/scraps/statusIndicator';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import type {DetectedPlatform} from 'sentry/components/onboarding/scm/useScmPlatformDetection';
import {Placeholder} from 'sentry/components/placeholder';
import {platforms} from 'sentry/data/platforms';
import {t, tct, tn} from 'sentry/locale';
import type {PlatformKey} from 'sentry/types/platform';

import {onActivateKey, ProviderHeaderCell, RowToggle} from './repoPickerTable';

const COLUMNS: TableColumnConfig[] = [{key: 'name', width: 'minmax(0, 1fr)'}];
const PLACEHOLDER_ROWS = 3;

interface DetectedRow {
  /**
   * Sorted, with "" for the repo root. Empty when the scan did not say where
   * it found the framework.
   */
  paths: string[];
  platform: PlatformKey;
}

/**
 * One row for each framework, in the order the scan ranked them. The folders
 * only tell the user where it was found: the next step is the same for each.
 */
function getRows(detected: DetectedPlatform[]): DetectedRow[] {
  const rows = new Map<PlatformKey, Set<string>>();
  for (const item of detected) {
    const paths = rows.get(item.platform) ?? new Set();
    item.paths?.forEach(path => paths.add(path));
    rows.set(item.platform, paths);
  }
  return Array.from(rows, ([platform, paths]) => ({
    platform,
    paths: Array.from(paths).toSorted((a, b) => a.localeCompare(b)),
  }));
}

function getFolderLabel(path: string) {
  return path === '' ? t('repository root') : `${path}/`;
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
  const rows = detected === null ? null : getRows(detected);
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
              {rows === null ? (
                <Tag variant="muted" icon={<StatusIndicator variant="accent" />}>
                  {t('Scanning')}
                </Tag>
              ) : (
                <Tag variant="muted">
                  {tn('%s framework', '%s frameworks', rows.length)}
                </Tag>
              )}
            </Flex>
          </ProviderHeaderCell>
        </Table.HeaderRow>
      </Table.Head>
      <Table.Body>
        {rows === null
          ? Array.from({length: PLACEHOLDER_ROWS}, (_, index) => (
              <PlaceholderRow key={index} />
            ))
          : rows.map(row => (
              <FrameworkRow
                key={row.platform}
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
  const pick = () => onPick(row.platform);

  return (
    <Table.Row>
      <Table.FullWidthCell>
        <RowToggle
          role="button"
          tabIndex={0}
          aria-label={name}
          aria-description={
            row.paths.length
              ? t('Found in %s', row.paths.map(getFolderLabel).join(', '))
              : undefined
          }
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
            <Stack gap="xs" minWidth={0}>
              <Text bold>{name}</Text>
              {row.paths.length > 0 && (
                <Flex wrap="wrap" align="center" gap="xs sm">
                  <Text size="sm" variant="muted">
                    {t('Found in')}
                  </Text>
                  {row.paths.map(path => (
                    <Text key={path} size="sm" variant="muted" italic={path === ''}>
                      {path === '' ? (
                        getFolderLabel(path)
                      ) : (
                        <InlineCode variant="neutral">{getFolderLabel(path)}</InlineCode>
                      )}
                    </Text>
                  ))}
                </Flex>
              )}
            </Stack>
          </Flex>
          {isSelected ? (
            <IconCheckmark variant="accent" />
          ) : (
            <IconChevron direction="right" variant="muted" />
          )}
        </RowToggle>
      </Table.FullWidthCell>
    </Table.Row>
  );
}

// Rows of the same height as the framework rows, so the table does not jump when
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
