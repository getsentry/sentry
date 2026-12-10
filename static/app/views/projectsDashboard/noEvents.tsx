import styled from '@emotion/styled';

import {Container} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';

type Props = {seriesCount: number};

export function NoEvents({seriesCount}: Props) {
  return (
    <Container position="absolute" top="0" left="0" bottom="0" right="0">
      <EmptyText seriesCount={seriesCount}>{t('No activity yet.')}</EmptyText>
    </Container>
  );
}

const EmptyText = styled('div')<Props>`
  display: flex;
  align-items: center;
  justify-content: center;
  margin-left: ${p => p.theme.space.xs};
  margin-right: ${p => p.theme.space.xs};
  height: ${p => (p.seriesCount > 1 ? '90px' : '150px')};
  color: ${p => p.theme.tokens.content.secondary};
`;
