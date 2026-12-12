import {Fragment} from 'react';
import {css} from '@emotion/react';

import {withForm} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';

import {
  signupDataSchema,
  signupFormOptions,
} from 'getsentry/components/signupForm/signupFormOptions';

import {
  createCaptchaChallengeError,
  getCaptchaChallengeError,
  getCaptchaChallengeErrorAttempt,
} from './recaptchaProof';
import {RecaptchaV2Challenge} from './recaptchaV2Challenge';
import {useRecaptchaV3} from './useRecaptchaV3';

const defaultProps: {name: 'captchaProof'; v2SiteKey: string; v3SiteKey: string} = {
  name: 'captchaProof',
  v2SiteKey: '',
  v3SiteKey: '',
};

/**
 * Prepares invisible reCAPTCHA v3 and stores the submit token in the field value.
 * A challenge error from token acquisition or the signup API reveals reCAPTCHA v2.
 * Solving v2 replaces the field value with the v2 proof and clears the submit error.
 * The challenge attempt remounts the widget when the API rejects a token or the user retries.
 */
export const RecaptchaField = withForm({
  ...signupFormOptions,
  props: defaultProps,
  render: function RecaptchaFieldRender({form, name, v2SiteKey, v3SiteKey}) {
    const v3 = useRecaptchaV3(v3SiteKey);

    return (
      <form.Field
        name={name}
        validators={{
          onSubmitAsync: async ({value, fieldApi, signal}) => {
            const submitError = fieldApi.state.meta.errorMap.onSubmit;
            if (getCaptchaChallengeErrorAttempt(submitError) !== undefined) {
              return submitError;
            }

            if (value?.version === 'v2') {
              return value.token ? undefined : createCaptchaChallengeError(value.attempt);
            }

            /**
             * Field validators run before form validators, so check the signup data
             * first. Request a fresh v3 token just before submission and save it to
             * the field so the submit handler can send it with the other values.
             */
            if (!signupDataSchema.safeParse(form.state.values).success) {
              return;
            }

            try {
              const token = await v3.getToken();
              if (!signal.aborted) {
                fieldApi.setValue({version: 'v3', token}, {dontValidate: true});
              }
              return;
            } catch {
              return signal.aborted ? undefined : getCaptchaChallengeError(value);
            }
          },
        }}
      >
        {field => {
          const proof = field.state.value;
          const v2Proof = proof?.version === 'v2' ? proof : undefined;
          const rejectedAttempt = getCaptchaChallengeErrorAttempt(
            field.state.meta.errorMap.onSubmit
          );
          const attempt = rejectedAttempt ?? v2Proof?.attempt;

          function updateChallenge(token: string | null, nextAttempt: number) {
            field.handleChange({version: 'v2', token, attempt: nextAttempt});
            field.setErrorMap({
              onSubmit: token ? undefined : createCaptchaChallengeError(nextAttempt),
            });
          }

          return (
            <Fragment>
              <div
                ref={v3.container}
                hidden={attempt !== undefined}
                css={v3WidgetStyles}
              />
              {attempt !== undefined && (
                <Stack
                  width="100%"
                  aria-invalid={!field.state.meta.isValid}
                  aria-label={t('reCAPTCHA challenge')}
                  role="group"
                  tabIndex={-1}
                >
                  <RecaptchaV2Challenge
                    key={attempt}
                    siteKey={v2SiteKey}
                    onRetry={() => updateChallenge(null, attempt + 1)}
                    onToken={token => updateChallenge(token, attempt)}
                  />
                </Stack>
              )}
            </Fragment>
          );
        }}
      </form.Field>
    );
  },
});

// The signup form displays the reCAPTCHA disclosure next to the submit action.
const v3WidgetStyles = css`
  .grecaptcha-badge {
    visibility: hidden;
  }
`;
