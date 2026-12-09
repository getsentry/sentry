import type {Theme} from '@emotion/react';

export type PerformanceScore = 'good' | 'needsImprovement' | 'bad' | 'none';

type PerformanceScoreColors = Record<
  PerformanceScore,
  {border: string; light: string; normal: string}
>;

export const makePerformanceScoreColors = (theme: Theme): PerformanceScoreColors => {
  return {
    good: {
      light: theme.tokens.background.transparent.success.muted,
      normal: theme.tokens.content.success,
      border: theme.tokens.border.success.vibrant,
    },
    needsImprovement: {
      light: theme.tokens.background.transparent.warning.muted,
      normal: theme.tokens.content.warning,
      border: theme.tokens.border.warning.vibrant,
    },
    bad: {
      light: theme.tokens.background.transparent.danger.muted,
      normal: theme.tokens.content.danger,
      border: theme.tokens.border.danger.vibrant,
    },
    none: {
      light: theme.tokens.background.transparent.neutral.muted,
      normal: theme.tokens.content.secondary,
      border: theme.tokens.border.secondary,
    },
  };
};
