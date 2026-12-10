import {css} from '@emotion/react';
import styled from '@emotion/styled';

import {Table} from '@sentry/scraps/table';

import {TopResultsIndicator} from 'sentry/views/discover/table/topResultsIndicator';
import {DetailsWrapper} from 'sentry/views/explore/logs/styles';
import {
  isEmbeddedMetricsSamplesTableSource,
  type MetricsSamplesTableSource,
} from 'sentry/views/explore/metrics/types';
import {StyledPanel} from 'sentry/views/explore/tables/tracesTable/styles';

export const StyledTopResultsIndicator = styled(TopResultsIndicator)``;

export const StyledSimpleTable = styled(Table)`
  position: relative;
  height: 100%;
  min-height: 0;
  grid-template-rows: auto minmax(0, 1fr);
  overflow-x: auto;
  overflow-y: hidden;

  > tbody {
    overflow-x: hidden;
    overflow-y: auto;
    min-height: 0;
    grid-auto-rows: min-content;
    scrollbar-gutter: stable;
  }
`;

export const LoadingMaskRow = styled(Table.Row)`
  position: static;

  &:not(:last-child) {
    border-bottom: 0;
  }
`;

export const TransparentLoadingMask = styled('td')`
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background-color: ${p => p.theme.tokens.background.secondary};
  opacity: 0.6;
  z-index: 1;
  display: flex;
  align-items: center;
  justify-content: center;
`;

export const WrappingText = styled('div')`
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  gap: ${p => p.theme.space.sm};
  align-items: center;
`;

export const StyledSimpleTableRowCell = styled(Table.RowCell)<{
  source: MetricsSamplesTableSource;
  noPadding?: boolean;
}>`
  /* Leave room for 24px cell actions and their hover and focus outlines. */
  min-height: 32px;
  padding: ${p =>
    p.noPadding
      ? 0
      : isEmbeddedMetricsSamplesTableSource(p.source)
        ? p.theme.space.xl
        : p.theme.space.lg};
  padding-top: ${p =>
    p.noPadding
      ? 0
      : isEmbeddedMetricsSamplesTableSource(p.source)
        ? p.theme.space.sm
        : p.theme.space.xs};
  padding-bottom: ${p =>
    p.noPadding
      ? 0
      : isEmbeddedMetricsSamplesTableSource(p.source)
        ? p.theme.space.sm
        : p.theme.space.xs};

  font-size: ${p => p.theme.font.size.sm};
`;

export const StyledSimpleTableHeaderCell = styled(Table.HeaderCell)<{
  source: MetricsSamplesTableSource;
  noPadding?: boolean;
}>`
  font-size: ${p => p.theme.font.size.sm};
  padding: ${p =>
    p.noPadding
      ? 0
      : isEmbeddedMetricsSamplesTableSource(p.source)
        ? p.theme.space.xl
        : p.theme.space.lg};
  padding-top: ${p =>
    p.noPadding
      ? 0
      : isEmbeddedMetricsSamplesTableSource(p.source)
        ? p.theme.space.sm
        : p.theme.space.xs};
  padding-bottom: ${p =>
    p.noPadding
      ? 0
      : isEmbeddedMetricsSamplesTableSource(p.source)
        ? p.theme.space.sm
        : p.theme.space.xs};
`;

export const StyledSimpleTableHeader = styled(Table.HeaderRow)`
  height: 33px;
  z-index: unset;
  position: sticky;
  top: 0;
`;

export const StickyTableRow = styled(Table.Row)<{sticky?: boolean}>`
  ${p =>
    p.sticky &&
    css`
      top: 0px;
      /* Stay above the expanded details row (z-index: 1) so cell action menus
      rendered inside this row are not covered by it. */
      z-index: 2;
      background: ${p.theme.tokens.background.primary};
      position: sticky;
      box-shadow: 0 2px 4px rgba(0, 0, 0, 0.05);
      margin-right: -15px;
      padding-right: calc(15px);
    `}
`;

export const DetailsContent = styled(StyledPanel)`
  display: flex;
  flex-direction: column;
  width: 100%;
  padding: ${p => p.theme.space.xs} ${p => p.theme.space.sm};
`;

export const MetricsDetailsWrapper = styled(DetailsWrapper)`
  border-top: 0;
  border-bottom: 0;
  margin-right: -15px;
  padding-right: calc(15px + ${p => p.theme.space.md});
`;

export const NumericSimpleTableRowCell = styled(StyledSimpleTableRowCell)`
  justify-content: flex-end;
`;
