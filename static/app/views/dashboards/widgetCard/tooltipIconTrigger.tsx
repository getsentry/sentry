import styled from '@emotion/styled';

export const TooltipIconTrigger = styled('button')`
  background: transparent;
  position: relative;

  width: 24px;
  height: 24px;

  padding: 0;
  margin: 0;
  border: none;

  line-height: ${p => p.theme.font.lineHeight.compressed};
  border-radius: 50%;

  &:focus {
    outline: none;
  }

  &:focus-visible {
    border-style: solid;
    border-width: ${p => p.theme.border.md};
    border-color: ${p => p.theme.tokens.focus.default};
    box-shadow: ${p => p.theme.tokens.focus.default} 0 0 0 1px;
  }
`;
