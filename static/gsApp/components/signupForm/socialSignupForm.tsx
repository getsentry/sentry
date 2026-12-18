import {useState} from 'react';
import {z} from 'zod';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';

import {DataResidencyField} from './dataResidencyField';
import {SignupAgreementFields} from './signupAgreementFields';
import {signupDataSchema} from './signupFormOptions';
import {SignupProfileFields} from './signupProfileFields';

/**
 * The identity a social login returned, which the signup completes.
 */
export type SocialSignupDetails = {
  email: string;
  name: string;
  organizationName: string;
  providerName: string;
};

const schema = signupDataSchema.pick({
  name: true,
  organizationName: true,
  dataStorageLocation: true,
  iAgree: true,
  subscribe: true,
});

type SocialSignupValues = z.input<typeof schema>;

type Props = {details: SocialSignupDetails; onComplete: (nextUrl: string) => void};

export function SocialSignupForm({details, onComplete}: Props) {
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const defaultValues: SocialSignupValues = {
    name: details.name,
    organizationName: details.organizationName,
    dataStorageLocation: null,
    iAgree: false,
    subscribe: false,
  };

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    onSubmit: async ({value, formApi}) => {
      setErrorMessage(null);
      try {
        const result = await fetchMutation<{nextUrl: string}>({
          method: 'POST',
          url: getApiUrl('/signup/social/'),
          data: schema.parse(value),
        });
        onComplete(result.nextUrl);
      } catch (error) {
        const fieldErrors =
          error instanceof RequestError
            ? requestErrorToFieldErrors(error, formApi.state.values)
            : {};
        setFieldErrors(formApi, fieldErrors);

        if (Object.keys(fieldErrors).length === 0) {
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
          <SignupProfileFields
            form={form}
            fields={{name: 'name', organizationName: 'organizationName'}}
            stacked
          />
          <DataResidencyField
            form={form}
            fields={{dataStorageLocation: 'dataStorageLocation'}}
          />
          <Stack gap="md" padding="md 0">
            <SignupAgreementFields
              form={form}
              fields={{iAgree: 'iAgree', subscribe: 'subscribe'}}
            />
          </Stack>
        </Stack>
      </form.AppForm>
      <Flex align="center" justify="end" gap="md">
        <form.Subscribe selector={state => state.isSubmitting}>
          {isSubmitting => (
            <Button
              variant="primary"
              type="submit"
              form={form.formId}
              busy={isSubmitting}
              disabled={isSubmitting}
            >
              {t('Create account')}
            </Button>
          )}
        </form.Subscribe>
      </Flex>
    </Stack>
  );
}
