import styled from '@emotion/styled';

export const GridCell = styled('div')`
  font-size: ${p => p.theme.font.size.md};
`;

export const GridCellNumber = styled(GridCell)`
  text-align: right;
  font-variant-numeric: tabular-nums;
  flex-grow: 1;
`;
