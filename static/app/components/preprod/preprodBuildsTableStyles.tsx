import styled from '@emotion/styled';

import {Link} from '@sentry/scraps/link';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';

export const BuildsTableGrid = styled(Table)`
  overflow: auto;
`;

export function buildsTableColumns(
  columns: TableColumnConfig[],
  showProjectColumn: boolean
) {
  return showProjectColumn ? columns : columns.filter(column => column.key !== 'project');
}

export const FullRowLink = styled(Link)`
  cursor: pointer;
  color: inherit;

  &:hover {
    color: inherit;
  }

  &::before {
    content: '';
    position: absolute;
    inset: 0;
  }
`;
