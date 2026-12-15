import {IconArrow} from '@sentry/icons/arrow';
import {IconBroadcast} from '@sentry/icons/broadcast';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {PlatformIcon} from 'platformicons';

import {Tag} from '@sentry/scraps/badge';
import {Flex} from '@sentry/scraps/layout';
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
          : detected.map(item => (
              <FrameworkRow
                key={item.platform}
                item={item}
                isSelected={item.platform === selectedPlatform}
                onPick={onPick}
              />
            ))}
      </Table.Body>
    </Table>
  );
}

function FrameworkRow({
  isSelected,
  item,
  onPick,
}: {
  isSelected: boolean;
  item: DetectedPlatform;
  onPick: (platform: PlatformKey) => void;
}) {
  const name = platforms.find(p => p.id === item.platform)?.name ?? item.platform;
  const pick = () => onPick(item.platform);

  return (
    <Table.Row>
      <Table.FullWidthCell>
        <RowToggle
          role="button"
          tabIndex={0}
          aria-label={name}
          aria-current={isSelected ? 'true' : undefined}
          onClick={pick}
          onKeyDown={event => onActivateKey(event, pick)}
          align="center"
          justify="between"
          gap="md"
          padding="lg xl"
        >
          <Flex align="center" gap="md" minWidth={0}>
            <PlatformIcon platform={item.platform} size={20} format="lg" alt="" />
            <Text bold>{name}</Text>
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

// Rows of the same height as the framework rows, so the table does not jump
// when the scan finishes.
function PlaceholderRow() {
  return (
    <Table.Row>
      <Table.FullWidthCell>
        <Flex align="center" gap="md" padding="lg xl">
          <Placeholder width="20px" height="20px" />
          <Placeholder width="120px" height="14px" />
        </Flex>
      </Table.FullWidthCell>
    </Table.Row>
  );
}
