import {css, type Theme} from '@emotion/react';

/**
 * The states of anything that can be selected in a picker, such as a day or a timezone.
 */
export function selectableStyles({
  theme,
  isSelected,
}: {
  theme: Theme;
  isSelected?: boolean;
}) {
  const {neutral, accent} = theme.tokens.interactive.transparent;
  const background = isSelected ? accent.selected.background : neutral.background;

  return css`
    border: 1px solid ${isSelected ? accent.border : 'transparent'};
    border-radius: ${theme.radius.md};
    background: ${background.rest};
    color: ${isSelected ? accent.content.primary : neutral.content.primary};
    font-weight: ${isSelected ? theme.font.weight.sans.medium : undefined};
    cursor: pointer;
    user-select: none;

    &:hover,
    &:focus-visible {
      background: ${background.hover};
    }

    &:active {
      background: ${background.active};
    }

    &:focus-visible,
    &:has(:focus-visible) {
      z-index: 1;
      ${theme.focusRing()}
    }
  `;
}
