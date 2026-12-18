import type {HTMLAttributes, MouseEvent, ReactNode} from 'react';
import isPropValid from '@emotion/is-prop-valid';
import {css} from '@emotion/react';
import styled from '@emotion/styled';
import {IconArrow} from '@sentry/icons/arrow';

import {FLEX_JUSTIFY_CONTENT, type FlexJustify} from '@sentry/scraps/layout';
import {Link, type LinkProps} from '@sentry/scraps/link';
import {Tooltip} from '@sentry/scraps/tooltip';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';

export type SortDirection = 'asc' | 'desc';

export function getAriaSort(
  direction: SortDirection | undefined
): 'ascending' | 'descending' | undefined {
  switch (direction) {
    case 'asc':
      return 'ascending';
    case 'desc':
      return 'descending';
    default:
      return undefined;
  }
}

export type ColumnAlign = 'left' | 'center' | 'right';

export const COLUMN_ALIGN_JUSTIFY = {
  center: 'center',
  left: 'start',
  right: 'end',
} as const satisfies Record<ColumnAlign, FlexJustify>;

interface SortableHeaderCellProps extends HTMLAttributes<HTMLDivElement> {
  align?: ColumnAlign;
  children?: ReactNode;
  direction?: SortDirection;
  onSort?: (event: MouseEvent) => void;
  overlays?: ReactNode;
  /**
   * Whether `to` should replace the history entry rather than pushing a new one.
   */
  replace?: boolean;
  /**
   * Sort destination to navigate to on sort.
   */
  to?: LinkProps['to'];
}

export function SortableHeaderCell({
  align,
  children,
  direction,
  onSort,
  overlays,
  replace,
  to,
  ...props
}: SortableHeaderCellProps) {
  const {t} = useTranslation();
  return (
    <HeaderCellContent
      {...props}
      align={align}
      as={to ? Link : onSort ? 'button' : 'div'}
      onClick={onSort}
      replace={to ? replace : undefined}
      to={to}
      type={!to && onSort ? 'button' : undefined}
    >
      {overlays}
      <Tooltip
        showOnlyOnOverflow
        skipWrapper
        title={children}
        aria-label={t('Column name')}
      >
        <Label align={align} grow={!direction}>
          {children}
        </Label>
      </Tooltip>
      {direction && (
        <IconArrow
          aria-hidden
          direction={direction === 'desc' ? 'down' : 'up'}
          size="xs"
        />
      )}
    </HeaderCellContent>
  );
}

const Label = styled('div', {
  shouldForwardProp: prop => prop !== 'align' && prop !== 'grow',
})<{grow: boolean; align?: ColumnAlign}>`
  margin: -${p => p.theme.space['2xs']};
  overflow: hidden;
  padding: ${p => p.theme.space['2xs']};
  text-overflow: ellipsis;
  white-space: nowrap;

  /* Without a sort arrow beside it, the label fills the cell so that content
     aligning itself, such as a right-aligned column label, has room to. */
  ${p =>
    p.grow &&
    css`
      flex: 1;
      text-align: ${p.align ?? 'left'};
    `}
`;

export const HeaderCellContent = styled('div', {
  shouldForwardProp: prop =>
    prop !== 'align' && (prop === 'to' || prop === 'replace' || isPropValid(prop)),
})<{align?: ColumnAlign; replace?: boolean; to?: LinkProps['to']; type?: 'button'}>`
  align-items: center;
  background: none;
  border: 0;
  color: inherit;
  cursor: ${p => (p.onClick || p.to ? 'pointer' : 'default')};
  display: flex;
  flex: 1;
  font: inherit;
  gap: ${p => p.theme.space.xs};
  margin: -${p => p.theme.space['2xs']};
  min-width: 0;
  overflow: hidden;
  padding: ${p => p.theme.space['2xs']};
  text-align: inherit;
  text-transform: inherit;

  ${p =>
    p.align &&
    css`
      justify-content: ${FLEX_JUSTIFY_CONTENT[COLUMN_ALIGN_JUSTIFY[p.align]]};
    `}

  &:hover,
  &:active,
  &:focus,
  &:visited {
    color: inherit;
  }
`;
