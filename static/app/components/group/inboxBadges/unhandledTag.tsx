import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

export function UnhandledTag() {
  return (
    <Text as="div" variant="danger" wrap="nowrap">
      {t('Unhandled')}
    </Text>
  );
}
