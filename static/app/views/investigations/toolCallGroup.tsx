import type {ReactNode} from 'react';

import {Disclosure} from '@sentry/scraps/disclosure';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t, tn} from 'sentry/locale';

/**
 * A run of an agent's tool calls, folded behind one line that counts them
 * ("4 tool calls"). It sits inside the agent's thinking block, between the
 * reasoning that led to the calls and the reasoning that followed them, and
 * starts closed: the calls are how the agent checked its reasoning, and few
 * readers want them.
 */
export function ToolCallGroup({calls, children}: {calls: number; children: ReactNode}) {
  return (
    <Disclosure size="xs" width="100%" minWidth={0}>
      <Disclosure.Title>
        <Text size="sm" variant="muted" monospace>
          {calls > 0 ? tn('%s tool call', '%s tool calls', calls) : t('Tool calls')}
        </Text>
      </Disclosure.Title>
      <Disclosure.Content>
        <Stack gap="xs">{children}</Stack>
      </Disclosure.Content>
    </Disclosure>
  );
}
