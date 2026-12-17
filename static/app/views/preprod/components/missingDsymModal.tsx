import {Fragment} from 'react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';

import {Stack} from '@sentry/scraps/layout';
import {openModal, type ModalRenderProps} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';

import {t, tn} from 'sentry/locale';

interface MissingDsymModalProps extends Pick<ModalRenderProps, 'Header' | 'Body'> {
  binaries: string[];
}

function MissingDsymModal({binaries, Header, Body}: MissingDsymModalProps) {
  return (
    <Fragment>
      <Header
        title={tn('Missing Debug Symbol', 'Missing Debug Symbols', binaries.length)}
      />
      <Body>
        <Stack gap="lg">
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
      </Body>
    </Fragment>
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
