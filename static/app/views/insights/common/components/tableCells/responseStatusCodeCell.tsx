import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import {HTTP_RESPONSE_STATUS_CODES} from 'sentry/views/insights/http/data/definitions';

interface Props {
  code: number;
}

export function ResponseStatusCodeCell({code}: Props) {
  const explanation = HTTP_RESPONSE_STATUS_CODES[code.toString()];

  return (
    <Tooltip
      disabled={!code}

      title={t('Status Code %(code)s “%(explanation)s”', {
        code,
        explanation: explanation ?? '',
      })}
    >
      {code}
    </Tooltip>
  );
}
