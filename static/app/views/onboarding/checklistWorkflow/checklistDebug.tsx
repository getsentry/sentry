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
