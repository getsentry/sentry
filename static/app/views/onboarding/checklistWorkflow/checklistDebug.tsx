import {Disclosure} from '@sentry/scraps/disclosure';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';

export function Loading({label}: {label: string}) {
  return (
    <Stack gap="xs">
      <Text variant="muted">{label}</Text>
      <LoadingIndicator size={16} />
    </Stack>
  );
}

export function Dump({value}: {value: unknown}) {
  return (
    <Text as="div" monospace size="sm" wrap="pre-wrap">
      {JSON.stringify(value, null, 2)}
    </Text>
  );
}

export function DumpDisclosure({title, value}: {title: string; value: unknown}) {
  return (
    <Disclosure size="sm">
      <Disclosure.Title>{title}</Disclosure.Title>
      <Disclosure.Content>
        <Dump value={value} />
      </Disclosure.Content>
    </Disclosure>
  );
}
