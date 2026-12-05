import {midnightNeutralHighlight} from './midnight';
import type {SentryTheme} from './theme';

export function getOverlayShadow(
  theme: SentryTheme,
  elevation: keyof SentryTheme['shadow']
) {
  const shadow = theme.shadow[elevation];

  return theme.type === 'dark' && theme.themeDark === 'midnight'
    ? `inset 0 1px 0 ${midnightNeutralHighlight}, ${shadow}`
    : shadow;
}
