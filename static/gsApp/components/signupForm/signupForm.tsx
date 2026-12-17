import {Fragment, useId, useState} from 'react';
import {IconHide} from '@sentry/icons/hide';
import {IconShow} from '@sentry/icons/show';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Checkbox} from '@sentry/scraps/checkbox';
import {ScrapsForm, useScrapsForm} from '@sentry/scraps/form';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {PasswordStrengthIndicator} from 'sentry/components/passwordStrengthIndicator';
import {t, tct} from 'sentry/locale';
import type {
  SignupAttribution,
  SignupResult,
  SignupSecondaryAction,
} from 'sentry/types/auth';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';

import {RecaptchaField} from './recaptcha/recaptchaField';
import {getCaptchaChallengeError} from './recaptcha/recaptchaProof';
import {DataResidencyField} from './dataResidencyField';
import {
  signupDataSchema,
  signupFormOptions,
  type SignupValues,
} from './signupFormOptions';

export type SignupCaptcha = {v2SiteKey: string; v3SiteKey: string};

type Props = {
  onComplete: (result: SignupResult) => void;
  signupCaptcha: SignupCaptcha;
  attribution?: SignupAttribution;
  initialCaptchaChallenge?: boolean;
  returnTo?: string;
  secondaryAction?: SignupSecondaryAction;
};

async function submitSignup(
  value: SignupValues,
  returnTo?: string,
  attribution: SignupAttribution = {referrer: 'in-app-signup'}
) {
  const {captchaProof} = value;
  if (!captchaProof?.token) {
    return;
  }

  const signupData = signupDataSchema.parse(value);
  const captchaData =
    captchaProof.version === 'v2'
      ? {captchaV2Token: captchaProof.token}
      : {captchaAction: 'signup', captchaToken: captchaProof.token};

  return fetchMutation<SignupResult>({
    method: 'POST',
    url: getApiUrl('/signup/'),
    options: returnTo ? {query: {next: returnTo}} : undefined,
    data: {
      ...signupData,
      ...captchaData,
      ...attribution,
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    },
  });
}

export function SignupForm({
  attribution,
  onComplete,
  returnTo,
  signupCaptcha,
  initialCaptchaChallenge,
  secondaryAction,
}: Props) {
  const [isPasswordVisible, setPasswordVisible] = useState(false);
  const [showPromoCode, setShowPromoCode] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const promoCheckboxId = useId();
  const promoFieldId = `${promoCheckboxId}-field`;

  const defaultValues: SignupValues = initialCaptchaChallenge
    ? {
        ...signupFormOptions.defaultValues,
        captchaProof: {version: 'v2', token: null, attempt: 0},
      }
    : signupFormOptions.defaultValues;

  const form = useScrapsForm({
    ...signupFormOptions,
    defaultValues,
    onSubmit: async ({value, createValidationError, formApi}) => {
      setErrorMessage(null);
      try {
        const result = await submitSignup(value, returnTo, attribution);

        if (result) {
          // The server consumed the v2 answer, so signing up with a different email needs a new challenge.
          if (value.captchaProof?.version === 'v2') {
            formApi.setFieldValue(
              'captchaProof',
              {version: 'v2', token: null, attempt: value.captchaProof.attempt + 1},
              {causeValidation: false}
            );
          }
          onComplete(result);
        }
      } catch (error) {
        const {captchaProof} = value;

        // Signup uses 422 for CAPTCHA rejection. The field error opens or refreshes the v2 challenge.
        if (error instanceof RequestError && error.status === 422) {
          return createValidationError({
            fields: {captchaProof: getCaptchaChallengeError(captchaProof)},
          });
        }

        const fieldErrors =
          error instanceof RequestError
            ? (requestErrorToFieldErrors(error, value) ?? {})
            : {};
        const hasFieldErrors = Object.keys(fieldErrors).length > 0;

        // The server may have consumed the v2 token even if signup failed for another reason.
        if (captchaProof?.version === 'v2') {
          fieldErrors.captchaProof = getCaptchaChallengeError(captchaProof);
        }

        if (!hasFieldErrors) {
          const message = t('Could not create your account. Try again.');
          setErrorMessage(getRequestErrorUserMessage(error, message));
        }
        return createValidationError({fields: fieldErrors});
      }
      return;
    },
  });

  return (
    <Stack width="100%" gap="2xl">
      <ScrapsForm form={form}>
        <Stack gap="lg">
          {errorMessage && (
            <Alert variant="danger" role="alert">
              {errorMessage}
            </Alert>
          )}
          <Grid columns="repeat(auto-fit, minmax(min(100%, 150px), 1fr))" gap="lg">
            <form.Field name="name">
              {field => (
                <field.Layout.Stack label={t('Name')} required>
                  <field.Input
                    value={field.value}
                    onChange={field.handleChange}
                    autoComplete="name"
                    placeholder={t('John Doe')}
                  />
                </field.Layout.Stack>
              )}
            </form.Field>
            <form.Field name="organizationName">
              {field => (
                <field.Layout.Stack label={t('Organization Name')} required>
                  <field.Input
                    value={field.value}
                    onChange={field.handleChange}
                    autoComplete="organization"
                    data-1p-ignore
                    placeholder={t('e.g. My Company')}
                  />
                </field.Layout.Stack>
              )}
            </form.Field>
          </Grid>
          <form.Field name="email">
            {field => (
              <field.Layout.Stack label={t('Email')} required>
                <field.Input
                  type="email"
                  value={field.value}
                  onChange={field.handleChange}
                  autoComplete="email"
                  placeholder={t('john@buggy.software')}
                />
              </field.Layout.Stack>
            )}
          </form.Field>
          <form.Field name="password">
            {field => (
              <field.Layout.Stack label={t('Password')} required>
                <field.Input
                  type={isPasswordVisible ? 'text' : 'password'}
                  value={field.value}
                  onChange={field.handleChange}
                  autoComplete="new-password"
                  placeholder="hunter2"
                  trailingItems={
                    <Fragment>
                      <PasswordStrengthIndicator value={field.value} />
                      <Button
                        size="xs"
                        variant="transparent"
                        icon={
                          isPasswordVisible ? (
                            <IconShow size="xs" />
                          ) : (
                            <IconHide size="xs" />
                          )
                        }
                        aria-label={
                          isPasswordVisible ? t('Hide password') : t('Show password')
                        }
                        onClick={() => setPasswordVisible(visible => !visible)}
                      />
                    </Fragment>
                  }
                />
              </field.Layout.Stack>
            )}
          </form.Field>
          <DataResidencyField
            form={form}
            fields={{dataStorageLocation: 'dataStorageLocation'}}
          />
          <Stack gap="md" padding="md 0">
            <form.Field name="iAgree">
              {field => (
                <field.Checkbox
                  checked={field.value}
                  onChange={field.handleChange}
                  required
                  label={tct(
                    'I agree to the [terms:Terms of Service] and the [privacy:Privacy Policy].',
                    {
                      terms: <ExternalLink href="https://sentry.io/terms/" />,
                      privacy: <ExternalLink href="https://sentry.io/privacy/" />,
                    }
                  )}
                />
              )}
            </form.Field>
            <form.Field name="subscribe">
              {field => (
                <field.Checkbox
                  checked={field.value}
                  onChange={field.handleChange}
                  label={t('I would like to receive updates via email.')}
                />
              )}
            </form.Field>
            <Grid columns="max-content minmax(0, 1fr)" gap="sm" align="center">
              <Checkbox
                id={promoCheckboxId}
                aria-controls={promoFieldId}
                checked={showPromoCode}
                onChange={event => {
                  const checked = event.target.checked;
                  setShowPromoCode(checked);
                  if (!checked) {
                    form.resetField('promoCode');
                  }
                }}
              />
              <Text as="label" htmlFor={promoCheckboxId} cursor="pointer" bold={false}>
                {t('I have a promo code')}
              </Text>
              <Container id={promoFieldId} column={2} hidden={!showPromoCode}>
                <form.Field name="promoCode">
                  {field => (
                    <field.Input
                      aria-label={t('Promo code')}
                      placeholder={t('Promo code')}
                      size="xs"
                      value={field.value}
                      onChange={field.handleChange}
                    />
                  )}
                </form.Field>
              </Container>
            </Grid>
          </Stack>
          <Text as="p" size="xs" variant="muted">
            {tct(
              "This form is protected by reCAPTCHA. [privacy:Google's Privacy Policy] and [terms:Google's Terms of Service] apply.",
              {
                privacy: <ExternalLink href="https://policies.google.com/privacy" />,
                terms: <ExternalLink href="https://policies.google.com/terms" />,
              }
            )}
          </Text>
          <RecaptchaField
            form={form}
            fields={{captchaProof: 'captchaProof'}}
            getSignupValues={() => form.state.values}
            {...signupCaptcha}
          />
        </Stack>
      </ScrapsForm>
      <Flex align="center" justify={secondaryAction ? 'between' : 'end'} gap="md">
        <form.Field name="captchaProof">
          {
            // oxlint-disable-next-line @sentry/scraps/require-field-component -- This observes CAPTCHA validity for the submit action.
            field => (
              <form.Subscribe selector={state => state.isSubmitting}>
                {isSubmitting => (
                  <Fragment>
                    {secondaryAction?.({isSubmitting})}
                    <Button
                      variant="primary"
                      type="submit"
                      form={form.formId}
                      busy={isSubmitting}
                      disabled={
                        isSubmitting ||
                        !field.meta.isValid ||
                        (field.value?.version === 'v2' && !field.value.token)
                      }
                    >
                      {t('Create account')}
                    </Button>
                  </Fragment>
                )}
              </form.Subscribe>
            )
          }
        </form.Field>
      </Flex>
    </Stack>
  );
}
