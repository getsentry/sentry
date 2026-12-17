import styled from '@emotion/styled';

/**
 * Mirrors the marker ECharts generates for tooltips, which we would otherwise
 * receive as an HTML string in `param.marker`.
 */
export const TooltipSeriesMarker = styled('span')<{markerColor: string}>`
  display: inline-block;
  margin-right: ${p => p.theme.space.xs};
  width: 10px;
  height: 10px;
  border-radius: ${p => p.theme.radius.full};
  background-color: ${p => p.markerColor};
`;
