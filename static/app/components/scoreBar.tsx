import {css} from '@emotion/react';
import styled from '@emotion/styled';

import {SIMILARITY_SCORE_COLORS} from './similarScoreCard';

const DEFAULT_THICKNESS = 4;

type Props = {
  score: number;
  className?: string;
  palette?: readonly string[];
  radius?: number;
  size?: number;
  vertical?: boolean;
};

function BaseScoreBar({
  score,
  className,
  vertical,
  size = 40,
  radius = 3,
  palette = SIMILARITY_SCORE_COLORS,
  ...props
}: Props) {
  const maxScore = palette.length;

  // Make sure score is between 0 and maxScore
  const scoreInBounds = score >= maxScore ? maxScore : score <= 0 ? 0 : score;
  // Make sure paletteIndex is 0 based
  const paletteIndex = scoreInBounds - 1;

  // Size of bar, depends on orientation, although we could just apply a transformation via css
  const barProps = {vertical, thickness: DEFAULT_THICKNESS, size, radius};

  return (
    <div className={className} {...props}>
      {Array.from({length: scoreInBounds}, (_, i) => (
        <Bar {...barProps} key={i} color={palette[paletteIndex]} />
      ))}
      {Array.from({length: maxScore - scoreInBounds}, (_, i) => (
        <Bar key={`empty-${i}`} {...barProps} empty />
      ))}
    </div>
  );
}

export const ScoreBar = styled(BaseScoreBar)`
  display: flex;

  ${p =>
    p.vertical
      ? css`
          flex-direction: column-reverse;
          justify-content: flex-end;
        `
      : css`
          min-width: 80px;
        `}
`;

type BarProps = {
  radius: number;
  size: number;
  thickness: number;
  color?: string;
  empty?: boolean;
  vertical?: boolean;
};

const Bar = styled('div')<BarProps>`
  border-radius: ${p => p.radius}px;
  margin: ${p => p.theme.space['2xs']};
  /* @TODO(jonasbadalic) This used to be defined on the theme, but is component specific and had no dark mode color. */
  background-color: ${p => (p.empty ? p.theme.colors.gray200 : p.color)};

  width: ${p => (p.vertical ? p.size : p.thickness)}px;
  height: ${p => (p.vertical ? p.thickness : p.size)}px;
`;
