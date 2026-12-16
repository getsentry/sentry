import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

export function UnhandledTag() {
  return (
    <Flex align="center" whiteSpace="nowrap">
      <Text variant="danger">{t('Unhandled')}</Text>
    </Flex>
  );
}
