import * as Sentry from '@sentry/react';

import {Tag} from '@sentry/scraps/badge';

import {t} from 'sentry/locale';
import {ImageStatus} from 'sentry/types/debugImage';

type Props = {status: ImageStatus};

export function Status({status}: Props) {
  switch (status) {
    case ImageStatus.OTHER:
    case ImageStatus.FETCHING_FAILED:
    case ImageStatus.MALFORMED:
    case ImageStatus.TIMEOUT: {
      return <Tag variant="danger">{t('Error')}</Tag>;
    }
    case ImageStatus.UNSUPPORTED: {
      return <Tag variant="danger">{t('Unsupported')}</Tag>;
    }
    case ImageStatus.MISSING: {
      return <Tag variant="danger">{t('Missing')}</Tag>;
    }
    case ImageStatus.FOUND: {
      return <Tag variant="success">{t('Ok')}</Tag>;
    }
    case ImageStatus.UNUSED: {
      return <Tag variant="muted">{t('Unreferenced')}</Tag>;
    }
    default: {
      Sentry.withScope(scope => {
        scope.setLevel('warning');
        Sentry.captureException(new Error('Unknown image status'));
      });
      return <Tag variant="muted">{t('Unknown')}</Tag>; // This shall not happen
    }
  }
}
