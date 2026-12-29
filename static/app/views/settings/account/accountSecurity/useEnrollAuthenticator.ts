import {useMutation} from '@tanstack/react-query';

import {openEmailVerification} from 'sentry/actionCreators/modal';
import {PRIMARY_EMAIL_VERIFICATION_REQUIRED} from 'sentry/constants/apiErrorCodes';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {RequestError} from 'sentry/utils/requestError/requestError';

import type {EnrollPayload} from './components/enrollFormTypes';

export function useEnrollAuthenticator(interfaceId: string) {
  return useMutation({
    ...apiOptions.asMutation<unknown, EnrollPayload>()(
      '/users/$userId/authenticators/$interfaceId/enroll/',
      {method: 'POST', path: {userId: 'me', interfaceId}}
    ),
    onError: error => {
      // The enroll page can be reached directly, bypassing the check on the
      // security page, so explain the server-side requirement here too
      const detail = error instanceof RequestError ? error.responseJSON?.detail : null;
      if (
        typeof detail === 'object' &&
        detail?.code === PRIMARY_EMAIL_VERIFICATION_REQUIRED
      ) {
        openEmailVerification({actionMessage: 'enrolling a 2FA device'});
      }
    },
  });
}
