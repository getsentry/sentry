import styled from '@emotion/styled';

export const PanelFooter = styled('div')`
  border-top: 1px solid ${p => p.theme.tokens.border.primary};
  color: ${p => p.theme.tokens.content.secondary};
  font-size: ${p => p.theme.font.size.md};
`;
