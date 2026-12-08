import {Fragment, type ReactNode} from 'react';
import styled from '@emotion/styled';

import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Heading} from '@sentry/scraps/text';

type InsightInfoModalOptions = {children: ReactNode; title: string};

type Props = ModalRenderProps & InsightInfoModalOptions;

export function InsightInfoModal({Header, Body, title, children}: Props) {
  return (
    <Fragment>
      <Header closeButton>
        <Heading as="h3" size="xl">
          {title}
        </Heading>
      </Header>
      <Body>{children}</Body>
    </Fragment>
  );
}

export const CodeBlockWrapper = styled('div')`
  max-height: 300px;
  overflow: auto;
  min-width: 0;
  width: 100%;
  padding: ${p => p.theme.space.sm} 0;
`;

export const InlineCode = styled('code')`
  background: ${p => p.theme.tokens.background.secondary};
  padding: ${p => p.theme.space.xs} ${p => p.theme.space.sm};
  border-radius: ${p => p.theme.radius.md};
  font-family: ${p => p.theme.font.family.mono};
  font-size: ${p => p.theme.font.size.sm};
  color: ${p => p.theme.tokens.content.accent};
`;
