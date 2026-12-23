import type {ReactNode} from 'react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';
import {IconPin} from '@sentry/icons/pin';

import {getDuration} from '@sentry/scraps/duration';
import {Container, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Pagination} from '@sentry/scraps/pagination';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {ANNOTATION_CATEGORIES} from 'sentry/components/charts/annotations/kinds';
import type {AnnotationItem} from 'sentry/components/charts/annotations/types';
import {TransparentLoadingMask} from 'sentry/components/charts/transparentLoadingMask';
import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {TimeSince} from 'sentry/components/timeSince';
import {t} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';
import {useOrganization} from 'sentry/utils/useOrganization';
import {makeReleasesPathname} from 'sentry/views/explore/releases/utils/pathnames';

import type {AnnotationCategoryColors} from './annotationCategoryColors';

const COLUMNS: TableColumnConfig[] = [
  {key: 'icon', width: 'max-content'},
  {key: 'description', width: 'minmax(0, 1fr)'},
  {key: 'time', width: 'max-content'},
  {key: 'pin', width: 'max-content'},
];

interface AnnotationsListProps {
  colors: AnnotationCategoryColors;
  empty: ReactNode;
  hasNext: boolean;
  hasPrevious: boolean;
  isUpdating: boolean;
  onPageChange: (delta: -1 | 1) => void;
  rows: readonly AnnotationItem[];
  onReleaseClick?: () => void;
}

export function AnnotationsList({
  rows,
  colors,
  empty,
  hasPrevious,
  hasNext,
  isUpdating,
  onPageChange,
  onReleaseClick,
}: AnnotationsListProps) {
  return (
    <Stack>
      <Container position="relative">
        <Table aria-label={t('Annotations')} columns={COLUMNS} aria-busy={isUpdating}>
          {rows.length === 0 ? <Table.Empty>{empty}</Table.Empty> : null}
          {rows.map(item => {
            const {itemLabel, icon: CategoryIcon} = ANNOTATION_CATEGORIES[item.category];
            return (
              <AnnotationRow key={item.id} pinned={item.pinned ?? false}>
                <Table.RowCell>
                  <Tooltip title={itemLabel} skipWrapper>
                    <CategoryIcon
                      size="xs"
                      aria-label={itemLabel}
                      style={{color: colors[item.category]}}
                    />
                  </Tooltip>
                </Table.RowCell>
                <Table.RowCell>
                  <AnnotationText item={item} onReleaseClick={onReleaseClick} />
                </Table.RowCell>
                <Table.RowCell>
                  <AnnotationTime item={item} />
                </Table.RowCell>
                <Table.RowCell>
                  {item.pinned ? (
                    <IconPin
                      isSolid
                      size="xs"
                      variant="accent"
                      aria-label={t('Pinned')}
                    />
                  ) : null}
                </Table.RowCell>
              </AnnotationRow>
            );
          })}
        </Table>
        <TransparentLoadingMask visible={isUpdating} />
      </Container>
      {(hasPrevious || hasNext) && (
        <Pagination
          previous={{disabled: !hasPrevious || isUpdating}}
          next={{disabled: !hasNext}}
          onCursor={(_cursor, delta) => onPageChange(delta)}
        />
      )}
    </Stack>
  );
}

interface AnnotationTextProps {
  item: AnnotationItem;
  onReleaseClick?: () => void;
}

function AnnotationText({
  item: {category, title, description},
  onReleaseClick,
}: AnnotationTextProps) {
  return (
    <Stack gap="2xs">
      <Text wordBreak="break-word">
        {category === 'release' ? (
          <ReleaseLink version={title} onClick={onReleaseClick} />
        ) : (
          title
        )}
      </Text>
      {description && description !== title ? (
        <Text variant="muted" wordBreak="break-word">
          {description}
        </Text>
      ) : null}
    </Stack>
  );
}

function ReleaseLink({version, onClick}: {version: string; onClick?: () => void}) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  return (
    <Link
      to={{
        pathname: makeReleasesPathname({
          organization,
          path: `/${encodeURIComponent(version)}/`,
        }),
        // "All Projects" isn't a project the release page can show.
        query: {project: selection.projects.filter(id => id !== ALL_ACCESS_PROJECTS)},
      }}
      onClick={onClick}
    >
      {version}
    </Link>
  );
}

function AnnotationTime({item: {start, end}}: {item: AnnotationItem}) {
  const rangeLabel =
    end === 'ongoing'
      ? t('Ongoing')
      : defined(end) && end > start
        ? t('for %s', getDuration((end - start) / 1000, {style: 'narrow'}))
        : undefined;
  return (
    <Stack align="end" gap="2xs">
      <Text variant="muted">
        <TimeSince
          date={start}
          unitStyle="short"
          tooltipShowSeconds
          tooltipPrefix={rangeLabel ? t('Started') : undefined}
        />
      </Text>
      {rangeLabel ? (
        <Text variant="muted" size="sm">
          {rangeLabel}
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
