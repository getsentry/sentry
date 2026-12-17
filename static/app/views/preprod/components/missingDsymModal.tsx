import {css} from '@emotion/react';
import styled from '@emotion/styled';
import {IconClose} from '@sentry/icons/close';

import {Button} from '@sentry/scraps/button';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {openModal, type ModalRenderProps} from '@sentry/scraps/modal';
import {Heading, Text} from '@sentry/scraps/text';

import {t, tn} from 'sentry/locale';

interface MissingDsymModalProps extends Pick<ModalRenderProps, 'closeModal' | 'Header'> {
  binaries: string[];
}

function MissingDsymModal({binaries, closeModal, Header}: MissingDsymModalProps) {
  const title = tn('Missing Debug Symbol', 'Missing Debug Symbols', binaries.length);
  return (
    <Stack gap="lg">
      <Header title={title} visuallyHidden />
      <Flex justify="center" align="center" width="100%" position="relative">
        <Heading as="h2">{title}</Heading>
        <Container
          position="absolute"
          top="50%"
          right={0}
          style={{transform: 'translateY(-50%)'}}
        >
          <Button
            onClick={closeModal}
            variant="transparent"
            icon={<IconClose />}
            size="sm"
            aria-label={t('Close')}
          />
        </Container>
      </Flex>

      <Text>
        {t(
          'The following binaries are missing debug symbols. Those binaries will not have a detailed breakdown in the size analysis.'
        )}
      </Text>

      <BinaryList gap="xs">
        {binaries.map(binary => (
          <BinaryItem key={binary}>
            <Text size="sm">{binary}</Text>
          </BinaryItem>
        ))}
      </BinaryList>
    </Stack>
  );
}

const BinaryList = styled(Stack)`
  max-height: 400px;
  overflow-y: auto;
  padding: ${p => p.theme.space.xl};
  background: ${p => p.theme.tokens.background.secondary};
  border-radius: ${p => p.theme.radius.md};
  border: 1px solid ${p => p.theme.tokens.border.primary};
`;

const BinaryItem = styled('div')`
  padding: ${p => p.theme.space.md} ${p => p.theme.space.lg};
  background: ${p => p.theme.tokens.background.primary};
  border: 1px solid ${p => p.theme.tokens.border.primary};

  code {
    font-family: ${p => p.theme.font.family.mono};
    word-break: break-all;
  }
`;

export function openMissingDsymModal(binaries: string[]) {
  openModal(deps => <MissingDsymModal {...deps} binaries={binaries} />, {
    modalCss: css`
      max-width: 600px;
    `,
  });
}
