import {Fragment, useId, useState, type ReactNode} from 'react';
import {IconHide} from '@sentry/icons/hide';
import {IconShow} from '@sentry/icons/show';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Checkbox} from '@sentry/scraps/checkbox';
import {setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {PasswordStrengthIndicator} from 'sentry/components/passwordStrengthIndicator';
import {t, tct} from 'sentry/locale';
import type {SignupResult} from 'sentry/types/auth';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {getSignupLocalities} from 'sentry/utils/cells';
import {fetchMutation} from 'sentry/utils/queryClient';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';

import {RecaptchaField} from './recaptcha/recaptchaField';
import {getCaptchaChallengeError} from './recaptcha/recaptchaProof';
import {
  signupDataSchema,
  signupFormOptions,
  type SignupValues,
} from './signupFormOptions';

export type SignupCaptcha = {v2SiteKey: string; v3SiteKey: string};

type Props = {
  onComplete: (result: SignupResult) => void;
  signupCaptcha: SignupCaptcha;
  initialCaptchaChallenge?: boolean;
  secondaryAction?: ReactNode;
};

async function submitSignup(value: SignupValues) {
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
    data: {
      ...signupData,
      ...captchaData,
      referrer: 'in-app-signup',
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    },
  });
}

export function SignupForm({
  onComplete,
  signupCaptcha,
  initialCaptchaChallenge,
  secondaryAction,
}: Props) {
  const residencyOptions = getSignupLocalities();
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
    onSubmit: async ({value, formApi}) => {
      setErrorMessage(null);
      try {
        const result = await submitSignup(value);

        if (result) {
          onComplete(result);
        }
      } catch (error) {
        const {captchaProof} = value;

        // Signup uses 422 for CAPTCHA rejection. The field error opens or refreshes the v2 challenge.
        if (error instanceof RequestError && error.status === 422) {
          setFieldErrors(formApi, {captchaProof: getCaptchaChallengeError(captchaProof)});
          return;
        }

        const fieldErrors =
          error instanceof RequestError
            ? requestErrorToFieldErrors(error, formApi.state.values)
            : {};
        const hasFieldErrors = Object.keys(fieldErrors).length > 0;

        // The server may have consumed the v2 token even if signup failed for another reason.
        if (captchaProof?.version === 'v2') {
          fieldErrors.captchaProof = getCaptchaChallengeError(captchaProof);
        }
        setFieldErrors(formApi, fieldErrors);

        if (!hasFieldErrors) {
          const message = t('Could not create your account. Try again.');
          setErrorMessage(getRequestErrorUserMessage(error, message));
        }
      }
    },
  });

  return (
    <Stack width="100%" gap="2xl">
      <form.AppForm form={form}>
        <Stack gap="lg">
          {errorMessage && (
            <Alert variant="danger" role="alert">
              {errorMessage}
            </Alert>
          )}
          <Grid columns="repeat(auto-fit, minmax(min(100%, 150px), 1fr))" gap="lg">
            <form.AppField name="name">
              {field => (
                <field.Layout.Stack label={t('Name')} required>
                  <field.Input
                    value={field.state.value}
                    onChange={field.handleChange}
                    autoComplete="name"
                    placeholder={t('John Doe')}
                  />
                </field.Layout.Stack>
              )}
            </form.AppField>
            <form.AppField name="organizationName">
              {field => (
                <field.Layout.Stack label={t('Organization Name')} required>
                  <field.Input
                    value={field.state.value}
                    onChange={field.handleChange}
                    autoComplete="organization"
                    data-1p-ignore
                    placeholder={t('e.g. My Company')}
                  />
                </field.Layout.Stack>
              )}
            </form.AppField>
          </Grid>
          <form.AppField name="email">
            {field => (
              <field.Layout.Stack label={t('Email')} required>
                <field.Input
                  type="email"
                  value={field.state.value}
                  onChange={field.handleChange}
                  autoComplete="email"
                  placeholder={t('john@buggy.software')}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="password">
            {field => (
              <field.Layout.Stack label={t('Password')} required>
                <field.Input
                  type={isPasswordVisible ? 'text' : 'password'}
                  value={field.state.value}
                  onChange={field.handleChange}
                  autoComplete="new-password"
                  placeholder="hunter2"
                  trailingItems={
                    <Fragment>
                      <PasswordStrengthIndicator value={field.state.value} />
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
          </form.AppField>
          <form.AppField name="dataStorageLocation">
            {field => (
              <Stack gap="xs">
                <Flex align="center" justify="between" gap="md">
                  <field.Meta.Label required>{t('Data Residency')}</field.Meta.Label>
                  <Stack minWidth="0">
                    <field.CompactSelect
                      value={field.state.value}
                      onChange={field.handleChange}
                      options={residencyOptions}
                      trigger={triggerProps => {
                        const icon = residencyOptions.find(
                          option => option.value === field.state.value
                        )?.leadingItems;
                        return (
                          <OverlayTrigger.Button
                            {...triggerProps}
                            icon={typeof icon === 'function' ? undefined : icon}
                            size="xs"
                            variant="transparent"
                          >
                            {field.state.value === null
                              ? t('Select a location')
                              : triggerProps.children}
                          </OverlayTrigger.Button>
                        );
                      }}
                    />
                  </Stack>
                </Flex>
                <field.Meta.HintText>
                  {tct(
                    'Choose where to store your organization’s data. Your selection is permanent once the organization is created. [learnMore:Learn more]',
                    {
                      learnMore: (
                        <ExternalLink href="https://docs.sentry.io/organization/data-storage-location/" />
                      ),
                    }
                  )}
                </field.Meta.HintText>
              </Stack>
            )}
          </form.AppField>
          <Stack gap="md" padding="md 0">
            <form.AppField name="iAgree">
              {field => (
                <field.Checkbox
                  checked={field.state.value}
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
            </form.AppField>
            <form.AppField name="subscribe">
              {field => (
                <field.Checkbox
                  checked={field.state.value}
                  onChange={field.handleChange}
                  label={t('I would like to receive updates via email.')}
                />
              )}
            </form.AppField>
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
                <form.AppField name="promoCode">
                  {field => (
                    <field.Input
                      aria-label={t('Promo code')}
                      placeholder={t('Promo code')}
                      size="xs"
                      value={field.state.value}
                      onChange={field.handleChange}
                    />
                  )}
                </form.AppField>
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
          <RecaptchaField form={form} name="captchaProof" {...signupCaptcha} />
        </Stack>
      </form.AppForm>
      <Flex align="center" justify={secondaryAction ? 'between' : 'end'} gap="md">
        {secondaryAction}
        <form.Subscribe
          selector={state =>
            [state.isSubmitting, state.fieldMeta.captchaProof?.isValid === false] as const
          }
        >
          {([isSubmitting, isCaptchaInvalid]) => (
            <Button
              variant="primary"
              type="submit"
              form={form.formId}
              busy={isSubmitting}
              disabled={isSubmitting || isCaptchaInvalid}
            >
              {t('Create account')}
            </Button>
          )}
        </form.Subscribe>
      </Flex>
    </Stack>
  );
}
