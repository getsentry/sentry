import {Tooltip} from '@sentry/scraps/tooltip';

import {t, tct} from 'sentry/locale';
import {HTTP_RESPONSE_STATUS_CODES} from 'sentry/views/insights/http/data/definitions';

interface Props {
  code: number;
}

export function ResponseStatusCodeCell({code}: Props) {
  const explanation = HTTP_RESPONSE_STATUS_CODES[code.toString()];

  return (
    <Tooltip
      disabled={!code}
      aria-label={t('HTTP status code')}
      title={tct('Status Code [code] “[explanation]”', {code, explanation})}
    >
      {code}
    </Tooltip>
  );
}
