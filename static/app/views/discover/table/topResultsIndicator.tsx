import styled from '@emotion/styled';

type TopResultsIndicatorProps = {count: number; index: number};

export const TopResultsIndicator = styled('div')<TopResultsIndicatorProps>`
  position: absolute;
  left: -1px;
  margin-top: 4.5px;
  width: 9px;
  height: 15px;
  border-radius: 0 ${p => p.theme.radius['2xs']} ${p => p.theme.radius['2xs']} 0;

  background-color: ${p => {
    // this background color needs to match the colors used in
    // app/components/charts/eventsChart so that the ordering matches

    // the color palette contains n + 1 colors, so we subtract 1 here
    return p.theme.chart.getColorPalette(p.count - 1)?.[p.index];
  }};
`;
