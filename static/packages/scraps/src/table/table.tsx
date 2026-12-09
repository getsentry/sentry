import type {ComponentProps, HTMLAttributes, MouseEvent, ReactNode, Ref} from 'react';
import {createContext, Fragment, useContext} from 'react';
import {css} from '@emotion/react';
import type {Theme} from '@emotion/react';
import styled from '@emotion/styled';

import {Alert} from '@sentry/scraps/alert';
import type {CSS} from '@sentry/scraps/cssTypes';
import {Flex, type FlexProps} from '@sentry/scraps/layout';
import type {LinkProps} from '@sentry/scraps/link';
import {PanelProvider} from '@sentry/scraps/panelProvider';
import {Separator} from '@sentry/scraps/separator';
import {Spinner} from '@sentry/scraps/spinner';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';

import {
  type ColumnAlign,
  HeaderCellContent,
  type SortDirection,
} from './sortableHeaderCell';
import {emptyCellStyle, fullWidthCellStyle} from './styles';
import {TableCore, type TableColumnConfig} from './tableCore';

type TableDensity = 'compressed' | 'default' | 'comfortable';

export const TABLE_HEADER_ROW_HEIGHT = {
  compressed: 26,
  default: 40,
  comfortable: 40,
} as const satisfies Record<TableDensity, number>;

const CELL_PADDING = {
  compressed: 'xs md',
  default: 'lg xl',
  comfortable: 'xl',
} as const satisfies Record<TableDensity, FlexProps<'td'>['padding']>;

const DensityContext = createContext<TableDensity>('default');

type TableSectionsProps =
  | {
      /**
       * Render `children` as the table's sections, such as its `Head` and `Body`,
       * instead of as the rows of a single body.
       */
      customSections: true;
      header?: never;
    }
  | {
      customSections?: false;
      /** The header row, rendered into the table's `<thead>`. */
      header?: ReactNode;
    };

type TableProps = Omit<HTMLAttributes<HTMLTableElement>, 'children'> &
  TableSectionsProps & {
    children?: ReactNode;
    columns?: TableColumnConfig[];
    density?: TableDensity;
    flexibleLastColumn?: boolean;
    maxHeight?: CSS['maxHeight'];
    minimumColumnWidth?: number;
    onColumnResize?: (index: number, width: number) => void;
    prependColumnWidths?: string[];
    ref?: Ref<HTMLTableElement>;
    scrollable?: boolean;
  };

interface HeaderCellProps extends HTMLAttributes<HTMLTableCellElement> {
  align?: ColumnAlign;
  columnIndex?: number;
  divider?: boolean;
  handleSortClick?: (event: MouseEvent) => void;
  replace?: boolean;
  sort?: SortDirection;
  to?: LinkProps['to'];
  variant?: HeaderCellVariant;
}

interface RowProps extends HTMLAttributes<HTMLTableRowElement> {
  ref?: Ref<HTMLTableRowElement>;
  variant?: 'default' | 'faded';
}

type HeaderCellVariant = 'default' | 'first' | 'remaining' | 'full-width';

export function Table({
  children,
  columns,
  customSections,
  density = 'default',
  header,
  ...props
}: TableProps) {
  // Most tables have fixed layouts, so their columns resize only when they opt in.
  const resolvedColumns = (columns ?? []).map(column => ({resizable: false, ...column}));

  return (
    <StyledTable columns={resolvedColumns} density={density} {...props}>
      <DensityContext value={density}>
        <PanelProvider>
          {customSections ? (
            children
          ) : (
            <Fragment>
              {header ? <TableCore.Head>{header}</TableCore.Head> : null}
              <TableCore.Body>{children}</TableCore.Body>
            </Fragment>
          )}
        </PanelProvider>
      </DensityContext>
    </StyledTable>
  );
}

function HeaderCell({
  align,
  children,
  sort,
  handleSortClick,
  to,
  variant = 'default',
  divider,
  ...props
}: HeaderCellProps) {
  const density = useContext(DensityContext);
  const showDivider = divider ?? (children !== undefined && children !== null);

  return (
    <ColumnHeaderCell
      {...props}
      align={align}
      density={density}
      interactive={!!(handleSortClick || to)}
      onSort={handleSortClick}
      // Always truthy, so HeadCell wraps the content even without a divider.
      overlays={
        <Fragment>
          {showDivider && <HeaderDivider orientation="vertical" aria-hidden />}
        </Fragment>
      }
      to={to}
      scope="col"
      sort={sort}
      variant={variant}
    >
      {children}
    </ColumnHeaderCell>
  );
}

type CustomHeaderCellProps = Omit<
  ComponentProps<typeof TableCore.HeadCell>,
  'align' | 'onSort' | 'overlays' | 'replace' | 'sort' | 'to'
>;

function CustomHeaderCell(props: CustomHeaderCellProps) {
  return <TableCore.HeadCell scope="col" {...props} />;
}

function HeaderRow(props: Omit<ComponentProps<typeof StyledHeaderRow>, 'density'>) {
  const density = useContext(DensityContext);

  return <StyledHeaderRow density={density} {...props} />;
}

function Row({children, variant = 'default', ref, ...props}: RowProps) {
  const density = useContext(DensityContext);

  return (
    <StyledRow divider={density === 'default'} variant={variant} ref={ref} {...props}>
      {children}
    </StyledRow>
  );
}

function RowCell({children, ...props}: FlexProps<'td'>) {
  const density = useContext(DensityContext);

  return (
    <Flex
      as="td"
      role="cell"
      align="center"
      overflow="hidden"
      padding={CELL_PADDING[density]}
      {...props}
    >
      {children}
    </Flex>
  );
}

const StyledTable = styled(TableCore, {
  shouldForwardProp: prop =>
    prop !== 'density' && prop !== 'maxHeight' && prop !== 'scrollable',
})<{density: TableDensity; maxHeight?: CSS['maxHeight']; scrollable?: boolean}>`
  background: ${p => p.theme.tokens.background.primary};
  border: 1px solid ${p => p.theme.tokens.border.primary};
  border-radius: ${p => p.theme.radius.md};
  position: relative;
  margin: 0;
  width: 100%;
  overflow: ${p => (p.scrollable ? 'auto' : 'hidden')};

  ${p =>
    p.density === 'compressed' &&
    css`
      font-size: ${p.theme.font.size.sm};
    `}

  ${p =>
    p.maxHeight &&
    css`
      max-height: ${p.maxHeight};
      min-height: 0;
    `}

  /* Pin the header to a definite track in tables that can scroll; a content-based
     header track lets Safari mis-size the <thead> on back/forward navigation. */
  ${p =>
    (p.scrollable || p.maxHeight) &&
    css`
      &:has(> thead + tbody) {
        grid-template-rows: ${TABLE_HEADER_ROW_HEIGHT[p.density]}px auto;
      }

      &:has(> thead + tbody + tbody) {
        grid-template-rows: ${TABLE_HEADER_ROW_HEIGHT[p.density]}px fit-content(100%) auto;
      }
    `}
`;

const StyledHeaderRow = styled(TableCore.Row, {
  shouldForwardProp: prop => prop !== 'density',
})<{density: TableDensity}>`
  background: ${p => p.theme.tokens.background.secondary};
  border-bottom: 1px solid ${p => p.theme.tokens.border.primary};
  border-radius: calc(${p => p.theme.radius.md} + 1px)
    calc(${p => p.theme.radius.md} + 1px) 0 0;
  text-transform: none;
  justify-content: left;
  padding: 0;
  min-height: ${p => TABLE_HEADER_ROW_HEIGHT[p.density]}px;
  align-items: center;
`;

const StyledRow = styled(TableCore.Row, {shouldForwardProp: prop => prop !== 'variant'})<{
  variant?: 'default' | 'faded';
}>`
  align-items: center;

  ${p =>
    p.variant === 'faded' &&
    css`
      [role='cell'] {
        opacity: 0.8;
      }
    `}
`;

const HeaderDivider = styled(Separator)`
  position: absolute;
  left: 0;
  align-self: center;
  height: 14px;
`;

const ColumnHeaderCell = styled(TableCore.HeadCell, {
  shouldForwardProp: prop =>
    prop !== 'density' && prop !== 'interactive' && prop !== 'variant',
})<{
  density: TableDensity;
  interactive: boolean;
  variant: HeaderCellVariant;
  align?: ColumnAlign;
}>`
  outline: none;
  padding: 0 ${p => (p.density === 'compressed' ? p.theme.space.md : p.theme.space.xl)};
  font-weight: ${p => p.theme.font.weight.sans.medium};
  font-size: ${p => (p.density === 'compressed' ? p.theme.font.size.sm : p.theme.font.size.md)};
  color: ${p => p.theme.tokens.content.secondary};

  display: flex;
  align-items: center;
  position: relative;
  justify-content: space-between;
  height: 100%;

  ${HeaderCellContent} {
    flex: 1;
    height: 100%;
    min-width: 0;

    ${p =>
      p.interactive &&
      css`
        &::after {
          content: '';
          inset: 0;
          pointer-events: none;
          position: absolute;
        }

        &:hover:where(:not(:focus-visible))::after {
          background: ${p.theme.tokens.interactive.transparent.neutral.background.hover};
        }

        &:active::after {
          background: ${p.theme.tokens.interactive.transparent.neutral.background.active};
        }
      `}
  }

  ${p =>
    !p.align &&
    css`
      ${HeaderCellContent} {
        justify-content: space-between;
      }
    `}

  ${HeaderCellContent}:focus-visible {
    box-shadow: inset 0 0 0 2px ${p => p.theme.tokens.focus.default};
  }

  &:first-of-type {
    ${HeaderDivider} {
      display: none;
    }
  }

  &[aria-sort] {
    color: ${p => p.theme.tokens.content.primary};
  }

  ${p =>
    p.variant === 'first' &&
    css`
      grid-column: 1;
    `}

  ${p =>
    p.variant === 'remaining' &&
    css`
      grid-column: 2 / -1;
    `}

  ${p =>
    p.variant === 'full-width' &&
    css`
      grid-column: 1 / -1;
      padding: 0;
    `}
`;

const rowLinkStyle = (p: {theme: Theme}) => css`
  /** Adjust margin/padding to account for StyledRowCell padding */
  margin: -${p.theme.space.lg} -${p.theme.space.xl};
  padding: ${p.theme.space.lg} ${p.theme.space.xl};

  /** Ensure cursor is set in case this is applied to a div */
  cursor: pointer;

  &:before {
    content: '';
    position: absolute;
    inset: 0;
  }
`;

const FullWidthCell = styled(RowCell)`
  grid-column: 1 / -1;
  ${fullWidthCellStyle}
`;

function FullWidthRow({children, ...props}: RowProps) {
  return (
    <Row {...props}>
      <FullWidthCell>{children}</FullWidthCell>
    </Row>
  );
}

const Empty = styled(TableCore.Status)`
  ${emptyCellStyle}
`;

function Loading(props: ComponentProps<typeof Empty>) {
  return (
    <Empty {...props}>
      <Spinner />
    </Empty>
  );
}

interface ErrorStatusProps {
  className?: string;
  message?: ReactNode;
  onRetry?: () => void;
}

function ErrorStatus({className, message, onRetry}: ErrorStatusProps) {
  const {t} = useTranslation();

  return (
    <Empty>
      <Alert.Container>
        <Alert
          variant="danger"
          data-test-id="loading-error"
          className={className}
          trailingItems={
            onRetry && (
              <Alert.Button onClick={onRetry} variant="secondary">
                {t('Retry')}
              </Alert.Button>
            )
          }
        >
          {message ?? t('There was an error loading data.')}
        </Alert>
      </Alert.Container>
    </Empty>
  );
}

Table.Body = TableCore.Body;
Table.Head = TableCore.Head;
Table.HeaderRow = HeaderRow;
Table.HeaderCell = HeaderCell;
Table.CustomHeaderCell = CustomHeaderCell;
Table.Row = Row;
Table.RowCell = RowCell;
Table.rowLinkStyle = rowLinkStyle;
Table.Empty = Empty;
Table.Error = ErrorStatus;
Table.Loading = Loading;
Table.FullWidthCell = FullWidthCell;
Table.FullWidthRow = FullWidthRow;
