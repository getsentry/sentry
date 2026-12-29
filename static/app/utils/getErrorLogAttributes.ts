import {
  SEARCH_ERROR__TYPE,
  SEARCH_HTTP__RESPONSE_STATUS_CODE,
} from '@sentry/conventions/attributes/search';

import {RequestError} from './requestError/requestError';

export function getErrorLogAttributes(error: unknown) {
  const status = error instanceof RequestError ? error.status : undefined;

  return {
    [SEARCH_ERROR__TYPE]: error instanceof Error ? error.name : typeof error,
    ...(status !== undefined && {[SEARCH_HTTP__RESPONSE_STATUS_CODE]: status}),
  };
}
