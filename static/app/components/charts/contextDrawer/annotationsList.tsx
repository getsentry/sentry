import styled from '@emotion/styled';
import {IconPin} from '@sentry/icons/pin';

import {useTimezone} from '@sentry/scraps/dateTime';
import {EmptyState} from '@sentry/scraps/emptyState';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Pagination} from '@sentry/scraps/pagination';
import type {TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {describeRelease} from 'sentry/components/charts/annotations/describeRelease';
import {ANNOTATION_CATEGORIES} from 'sentry/components/charts/annotations/kinds';
import {formatAnnotationTime} from 'sentry/components/charts/annotations/summarizeAnnotation';
import type {AnnotationItem} from 'sentry/components/charts/annotations/types';
import {getFlagActionLabel} from 'sentry/components/featureFlags/utils';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {SimpleTable} from 'sentry/components/tables/simpleTable';
import {t} from 'sentry/locale';
import type {Release} from 'sentry/types/release';

import {useReleaseDetails} from './useReleaseDetails';

const COLUMNS: TableColumnConfig[] = [
  {key: 'icon', width: 'max-content'},
  {key: 'description', width: 'minmax(0, 1fr)'},
  {key: 'time', width: 'max-content'},
  {key: 'pin', width: 'max-content'},
];

interface AnnotationsListProps {
  onPageChange: (page: number) => void;
  page: number;
  pageCount: number;
  rows: readonly AnnotationItem[];
  isFiltered?: boolean;
}

export function AnnotationsList({
  rows,
  page,
  pageCount,
  isFiltered = false,
  onPageChange,
}: AnnotationsListProps) {
  const {selection} = usePageFilters();
  const userTimezone = useTimezone();
  const timezone = selection.datetime.utc ? 'UTC' : userTimezone;
  const releasesByVersion = useReleaseDetails(rows);

  if (rows.length === 0) {
    return (
      <EmptyState
        title={t('No annotations')}
        description={
          isFiltered
            ? t('No annotations match the selected types.')
            : t('There are no annotations in this time range.')
        }
      />
    );
  }

  return (
    <Stack>
      <SimpleTable aria-label={t('Annotations')} columns={COLUMNS}>
        {rows.map(item => {
          const {label, icon: CategoryIcon} = ANNOTATION_CATEGORIES[item.category];
          const Row = item.pinned ? PinnedRow : SimpleTable.Row;
          return (
            <Row key={item.id}>
              <SimpleTable.RowCell>
                <Tooltip title={label} skipWrapper>
                  <CategoryIcon size="xs" variant="muted" aria-label={label} />
                </Tooltip>
              </SimpleTable.RowCell>
              <SimpleTable.RowCell>
                <AnnotationDescription
                  item={item}
                  release={releasesByVersion.get(item.title)}
                />
              </SimpleTable.RowCell>
              <SimpleTable.RowCell>
                <Text variant="muted">{formatAnnotationTime(item, timezone)}</Text>
              </SimpleTable.RowCell>
              <SimpleTable.RowCell>
                {item.pinned ? (
                  <IconPin isSolid size="xs" variant="accent" aria-label={t('Pinned')} />
                ) : null}
              </SimpleTable.RowCell>
            </Row>
          );
        })}
      </SimpleTable>
      {pageCount > 1 && (
        <Pagination
          previous={{cursor: String(page - 1), disabled: page === 0}}
          next={{cursor: String(page + 1), disabled: page >= pageCount - 1}}
          onCursor={cursor => onPageChange(Number(cursor))}
        />
      )}
    </Stack>
  );
}

function AnnotationDescription({
  item,
  release,
}: {
  item: AnnotationItem;
  release?: Release;
}) {
  switch (item.kind) {
    case 'release':
      return <Text wordBreak="break-word">{describeRelease(item.title, release)}</Text>;
    case 'flag':
      return (
        <Flex align="center" gap="sm" wrap="wrap">
          <Text wordBreak="break-word">{item.title}</Text>
          {item.action ? getFlagActionLabel(item.action) : null}
        </Flex>
      );
    case 'timeseriesAnnotation':
      return <Text wordBreak="break-word">{item.title}</Text>;
  }
}

// Placeholder treatment for pinned rows until the design settles.
const PinnedRow = styled(SimpleTable.Row)`
  background: ${p => p.theme.tokens.background.transparent.accent.muted};
`;
