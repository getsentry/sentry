import {css} from '@emotion/react';
import styled from '@emotion/styled';
import {IconPin} from '@sentry/icons/pin';

import {useTimezone} from '@sentry/scraps/dateTime';
import {Stack} from '@sentry/scraps/layout';
import {Pagination} from '@sentry/scraps/pagination';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {ANNOTATION_CATEGORIES} from 'sentry/components/charts/annotations/kinds';
import {formatAnnotationTime} from 'sentry/components/charts/annotations/summarizeAnnotation';
import type {AnnotationItem} from 'sentry/components/charts/annotations/types';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';

import type {AnnotationCategoryColors} from './annotationCategoryColors';

const COLUMNS: TableColumnConfig[] = [
  {key: 'icon', width: 'max-content'},
  {key: 'description', width: 'minmax(0, 1fr)'},
  {key: 'time', width: 'max-content'},
  {key: 'pin', width: 'max-content'},
];

interface AnnotationsListProps {
  colors: AnnotationCategoryColors;
  onPageChange: (page: number) => void;
  page: number;
  pageCount: number;
  rows: readonly AnnotationItem[];
}

export function AnnotationsList({
  rows,
  colors,
  page,
  pageCount,
  onPageChange,
}: AnnotationsListProps) {
  const {selection} = usePageFilters();
  const userTimezone = useTimezone();
  const timezone = selection.datetime.utc ? 'UTC' : userTimezone;

  return (
    <Stack>
      <Table aria-label={t('Annotations')} columns={COLUMNS}>
        {rows.map(item => {
          const {label, icon: CategoryIcon} = ANNOTATION_CATEGORIES[item.category];
          return (
            <AnnotationRow key={item.id} pinned={item.pinned ?? false}>
              <Table.RowCell>
                <Tooltip title={label} skipWrapper>
                  <CategoryIcon
                    size="xs"
                    aria-label={label}
                    style={{color: colors[item.category]}}
                  />
                </Tooltip>
              </Table.RowCell>
              <Table.RowCell>
                <AnnotationText item={item} />
              </Table.RowCell>
              <Table.RowCell>
                <Text variant="muted">{formatAnnotationTime(item, timezone)}</Text>
              </Table.RowCell>
              <Table.RowCell>
                {item.pinned ? (
                  <IconPin isSolid size="xs" variant="accent" aria-label={t('Pinned')} />
                ) : null}
              </Table.RowCell>
            </AnnotationRow>
          );
        })}
      </Table>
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

function AnnotationText({item: {title, description}}: {item: AnnotationItem}) {
  return (
    <Stack gap="2xs">
      <Text wordBreak="break-word">{title}</Text>
      {description && description !== title ? (
        <Text variant="muted" wordBreak="break-word">
          {description}
        </Text>
      ) : null}
    </Stack>
  );
}

const AnnotationRow = styled(Table.Row, {shouldForwardProp: prop => prop !== 'pinned'})<{
  pinned: boolean;
}>`
  /* Placeholder treatment for pinned rows until the design settles */
  ${p =>
    p.pinned &&
    css`
      background: ${p.theme.tokens.background.transparent.accent.muted};
    `}

  &:hover {
    background: ${p => p.theme.tokens.interactive.transparent.neutral.background.hover};
  }
`;
