import type * as React from 'react';
import styled from '@emotion/styled';
import type {Placement} from '@floating-ui/react-dom';

import {useResolvedTheme} from '@sentry/scraps/theme';

export interface OverlayArrowProps extends React.ComponentPropsWithRef<'div'> {
  placement?: Placement;
  ref?: React.Ref<HTMLDivElement>;
  size?: number;
  strokeWidth?: number;
}

const sizeRatio = 0.5;
const heightRatio = 0.3;

export function OverlayArrow({placement, ref, size = 16, ...props}: OverlayArrowProps) {
  const theme = useResolvedTheme();
  const background =
    theme.type === 'dark' && theme.themeDark === 'midnight'
      ? theme.tokens.background.overlay
      : theme.tokens.background.primary;

  const offset = placement?.startsWith('top') ? 3 : 1.5;
  const topOffset = placement?.startsWith('top') ? 3 : 1;

  return (
    // `data-overlay-arrow` lets overlay positioning find the arrow
    <OverlayArrowWrap
      data-overlay-arrow
      dimensions={size}
      ref={ref}
      placement={placement}
      {...props}
    >
      <svg
        viewBox={`0 0 ${size} ${size * sizeRatio}`}
        fill="none"
        style={{display: 'block'}}
      >
        {placement?.startsWith('left') || placement?.startsWith('right') ? (
          <polygon
            transform={`translate(${placement?.startsWith('right') ? 2 : 0}, 0)`}
            points={`
              -2,0
              ${size},0
              ${size / 2},${size * heightRatio + topOffset}
              ${size / 2 - 2},${size * heightRatio + topOffset}`}
            fill={theme.tokens.border.primary}
          />
        ) : null}
        <polygon
          points={`0,0 ${size},0 ${size / 2},${size * heightRatio + topOffset}`}
          fill={theme.tokens.border.primary}
        />
        <polygon
          points={`${offset},0 ${size - offset}, 0 ${size / 2},${size * heightRatio}`}
          fill={background}
        />
      </svg>
    </OverlayArrowWrap>
  );
}

const OverlayArrowWrap = styled('div')<{dimensions: number; placement?: Placement}>`
  width: ${p => p.dimensions}px;
  height: ${p =>
    p.placement?.startsWith('left') || p.placement?.startsWith('right')
      ? p.dimensions
      : p.dimensions * sizeRatio}px;
  position: absolute;
  transform-origin: center;

  ${p =>
    p.placement?.startsWith('top') && 'top: 100%; left: 50%; transform: rotate(0deg);'}
  ${p =>
    p.placement?.startsWith('bottom') &&
    'bottom: 100%; left: 50%; transform: rotate(180deg);'}
  ${p =>
    p.placement?.startsWith('left') && 'left: 100%; top: 50%; transform: rotate(-90deg);'}
  ${p =>
    p.placement?.startsWith('right') &&
    'right: 100%; top: 50%; transform: rotate(90deg);'}
`;
