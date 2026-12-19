import {Fragment, useMemo, useState} from 'react';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconChevron} from '@sentry/icons/chevron';
import {PlatformIcon} from 'platformicons';

import {Input} from '@sentry/scraps/input';
import {Flex, Stack} from '@sentry/scraps/layout';
import {createFilter} from '@sentry/scraps/select';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {
  platformOptionGroups,
  type platformOptions,
} from 'sentry/components/onboarding/scm/scmPlatformHelpers';
import {t} from 'sentry/locale';
import type {PlatformKey} from 'sentry/types/platform';

import {onActivateKey, RowToggle} from './repoPickerTable';

type PlatformOption = (typeof platformOptions)[number];

const COLUMNS: TableColumnConfig[] = [{key: 'name', width: 'minmax(0, 1fr)'}];
const TABLE_MAX_HEIGHT = 400;

// The same matching as the SCM onboarding's platform picker, so a search finds
// the same frameworks in both.
const matchesPlatformOption = createFilter({
  stringify: (option: PlatformOption) =>
    option.textValue ?? `${option.label} ${option.value}`,
});

interface FrameworkPickerTableProps {
  onPick: (platform: PlatformKey) => void;
  selectedPlatform: PlatformKey | null;
  /**
   * Focuses the search, so the user can type as soon as the list shows.
   */
  autoFocus?: boolean;
}

/**
 * Every framework, popular ones first, with a filter above. Picking one is a
 * single click, like picking a repo.
 */
export function FrameworkPickerTable({
  autoFocus,
  onPick,
  selectedPlatform,
}: FrameworkPickerTableProps) {
  const [query, setQuery] = useState('');
  const groups = useMemo(
    () =>
      platformOptionGroups
        .map(group => ({
          ...group,
          options: group.options.filter(option => matchesPlatformOption(option, query)),
        }))
        .filter(group => group.options.length > 0),
    [query]
  );

  return (
    <Stack gap="md">
      <Input
        type="search"
        autoFocus={autoFocus}
        aria-label={t('Search languages and frameworks')}
        placeholder={t('Search languages and frameworks')}
        value={query}
        onChange={event => setQuery(event.target.value)}
      />
      <Table
        aria-label={t('Frameworks')}
        columns={COLUMNS}
        customSections
        maxHeight={`${TABLE_MAX_HEIGHT}px`}
        scrollable
      >
        <Table.Body>
          {groups.length === 0 ? (
            <Table.Row>
              <Table.FullWidthCell>
                <Flex justify="center" padding="xl" flexGrow={1}>
                  <Text variant="muted">{t('No frameworks match your search')}</Text>
                </Flex>
              </Table.FullWidthCell>
            </Table.Row>
          ) : (
            groups.map(group => (
              <Fragment key={group.label}>
                <Table.Row>
                  <Table.FullWidthCell>
                    <Flex padding="sm xl" flexGrow={1} background="secondary">
                      <Text size="sm" bold variant="muted">
                        {group.label}
                      </Text>
                    </Flex>
                  </Table.FullWidthCell>
                </Table.Row>
                {group.options.map(option => (
                  <FrameworkRow
                    key={option.value}
                    option={option}
                    isSelected={option.value === selectedPlatform}
                    onPick={onPick}
                  />
                ))}
              </Fragment>
            ))
          )}
        </Table.Body>
      </Table>
    </Stack>
  );
}

function FrameworkRow({
  isSelected,
  onPick,
  option,
}: {
  isSelected: boolean;
  onPick: (platform: PlatformKey) => void;
  option: PlatformOption;
}) {
  const pick = () => onPick(option.value);

  return (
    <Table.Row>
      <Table.FullWidthCell>
        <RowToggle
          role="button"
          tabIndex={0}
          aria-label={option.label}
          aria-current={isSelected ? 'true' : undefined}
          onClick={pick}
          onKeyDown={event => onActivateKey(event, pick)}
          align="center"
          justify="between"
          gap="md"
          padding="md xl"
          flexGrow={1}
        >
          <Flex align="center" gap="md" minWidth={0}>
            <PlatformIcon platform={option.value} size={20} format="lg" alt="" />
            <Text>{option.label}</Text>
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
