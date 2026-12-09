import {z} from 'zod';

import {t} from 'sentry/locale';

export const captchaProofSchema = z
  .discriminatedUnion('version', [
    z.object({version: z.literal('v3'), token: z.string()}),
    z.object({
      version: z.literal('v2'),
      token: z.string().nullable(),
      attempt: z.number(),
    }),
  ])
  .nullable();

export type CaptchaProof = z.infer<typeof captchaProofSchema>;

export function createCaptchaChallengeError(challengeAttempt: number) {
  return {message: t('CAPTCHA verification required'), challengeAttempt};
}

export function getCaptchaChallengeError(proof: CaptchaProof) {
  return createCaptchaChallengeError(proof?.version === 'v2' ? proof.attempt + 1 : 0);
}

export function getCaptchaChallengeErrorAttempt(error: unknown) {
  if (
    error &&
    typeof error === 'object' &&
    'challengeAttempt' in error &&
    typeof error.challengeAttempt === 'number'
  ) {
    return error.challengeAttempt;
  }

  return;
}
