import {useMutation} from '@tanstack/react-query';

import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import type {AuthenticatedResult, MfaMethod} from 'sentry/views/authV2/authLogin/types';

export interface EmailAuthCredentials {
  email: string;
  password: string;
}

export type EmailAuthResult =
  | {methods: MfaMethod[]; status: 'mfa-required'}
  | (AuthenticatedResult & {status: 'authenticated'});

export interface EmailVerificationRequired {
  credentials: EmailAuthCredentials;
  maskedEmail: string;
  status: 'email-verification-required';
}

type EmailAuthResponse =
  | {mfaMethods: MfaMethod[]; mfaRequired: true}
  | AuthenticatedResult;

function getEmailAuthResult(response: EmailAuthResponse): EmailAuthResult {
  if ('mfaRequired' in response) {
    return {status: 'mfa-required', methods: response.mfaMethods};
  }

  return {status: 'authenticated', nextUri: response.nextUri, user: response.user};
}

/**
 * Authenticate with an email address and password. The organization slug is a hint
 * for the post-authentication destination; organization SSO requirements may send
 * the user elsewhere.
 */
export function useEmailAuth(organizationSlug?: string) {
  const mutation = useMutation({
    mutationFn: async (
      credentials: EmailAuthCredentials
    ): Promise<EmailAuthResult | EmailVerificationRequired> => {
      const {email, password} = credentials;
      const response = await fetchMutation<
        EmailAuthResponse | {emailVerificationRequired: true; maskedEmail: string}
      >({
        url: getApiUrl('/auth/login/'),
        method: 'POST',
        data: {username: email, password, orgSlug: organizationSlug ?? null},
      });

      if ('emailVerificationRequired' in response) {
        return {
          status: 'email-verification-required',
          credentials,
          maskedEmail: response.maskedEmail,
        };
      }

      return getEmailAuthResult(response);
    },
  });

  return {
    authenticate: mutation.mutate,
    errorMessage: mutation.error ? getEmailAuthErrorMessage(mutation.error) : null,
    isPending: mutation.isPending,
    reset: mutation.reset,
    result: mutation.isSuccess ? mutation.data : null,
  };
}

/**
 * Finish a login that needs the code that was emailed when the password was accepted.
 */
export function useEmailVerification() {
  const mutation = useMutation({
    mutationFn: async (code: string) =>
      getEmailAuthResult(
        await fetchMutation<EmailAuthResponse>({
          url: getApiUrl('/auth/login/verify/'),
          method: 'POST',
          data: {code},
        })
      ),
  });

  return {
    errorMessage: mutation.error
      ? getRequestErrorUserMessage(
          mutation.error,
          t('Unable to verify the code. Please try again.')
        )
      : null,
    isPending: mutation.isPending,
    reset: mutation.reset,
    result: mutation.data ?? null,
    verify: mutation.mutate,
  };
}

function getEmailAuthErrorMessage(error: Error): string {
  if (error instanceof RequestError) {
    const errors = error.responseJSON?.errors;

    if (errors && typeof errors === 'object' && '__all__' in errors) {
      const messages = errors.__all__;

      if (Array.isArray(messages) && typeof messages[0] === 'string') {
        return messages[0];
      }
    }
  }

  return getRequestErrorUserMessage(error, t('Unable to log in. Please try again.'));
}
