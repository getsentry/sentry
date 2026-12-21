import {useEffect, useState} from 'react';
import {css, useTheme} from '@emotion/react';
import {IconWarning} from '@sentry/icons/warning';

import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {pulsingIndicatorStyles} from 'sentry/styles/pulsingIndicator';

const SLOW_CONNECTION_MS = 2 * 60_000;
// Matches HANDOFF_LIFETIME in sentry/agent_handoff/codes.py. The prompt is minted on
// its first copy, so this component is keyed by handoff and times from that copy.
const HANDOFF_LIFETIME_MS = 15 * 60_000;

type WaitPhase = 'waiting' | 'slow' | 'expired';

function useWaitPhase(): WaitPhase {
  const [phase, setPhase] = useState<WaitPhase>('waiting');

  useEffect(() => {
    const slow = window.setTimeout(() => setPhase('slow'), SLOW_CONNECTION_MS);
    const expired = window.setTimeout(() => setPhase('expired'), HANDOFF_LIFETIME_MS);
    return () => {
      window.clearTimeout(slow);
      window.clearTimeout(expired);
    };
  }, []);

  return phase;
}

/**
 * Tells the user that Sentry is waiting for their agent after they copied the
 * prompt, since connecting can take a while. Key it by handoff ID so a new prompt
 * restarts the wait.
 */
export function AgentConnectionWaiting() {
  const theme = useTheme();
  const phase = useWaitPhase();

  return (
    <Flex role="status" gap="lg" align="start" padding="sm 0 0">
      <Flex align="center" justify="center" width="16px" height="20px" flexShrink={0}>
        {phase === 'expired' ? (
          <IconWarning size="sm" variant="warning" />
        ) : (
          <Container
            css={[
              pulsingIndicatorStyles({theme}),
              css`
                --pulsingIndicatorBg: ${theme.tokens.graphics.accent.vibrant};
                --pulsingIndicatorRing: ${theme.tokens.background.transparent.accent.muted};
              `,
            ]}
          />
        )}
      </Flex>
      <Stack gap="xs">
        <Text bold>
          {phase === 'expired'
            ? t('Your prompt expired')
            : t('Waiting for your agent to connect')}
        </Text>
        <Text variant="secondary" size="sm">
          {phase === 'waiting'
            ? t(
                'Paste the prompt into your coding agent. This page continues on its own once it connects.'
              )
            : phase === 'slow'
              ? t(
                  'Taking a while? Check that your agent can run terminal commands and isn’t waiting for you to approve a step.'
                )
              : t(
                  'Prompts expire after 15 minutes. If your agent hasn’t started yet, copy a new prompt.'
                )}
        </Text>
      </Stack>
    </Flex>
  );
}
