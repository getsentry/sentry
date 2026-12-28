import {z} from 'zod';

import {defaultFormOptions, formOptions} from '@sentry/scraps/form';

import {t} from 'sentry/locale';

import {captchaProofSchema} from './recaptcha/recaptchaProof';

const markupOrUrl = /[<>]|https?:\/\//i;

/**
 * The signup serializer and password validators count Unicode code points.
 */
function characterCount(value: string) {
  return [...value].length;
}

export const signupDataSchema = z.object({
  email: z.email(t('Enter a valid email address')),
  dataStorageLocation: z
    .string()
    .min(1, t('Select a data storage location'))
    // The GetSentry signup API limits locality codes to two characters.
    .max(2, t('Select a valid data storage location'))
    .nullable()
    .refine(
      (location): location is string => location !== null,
      t('Select a data storage location')
    ),
  organizationName: z
    .string()
    .trim()
    .min(1, t('Enter your organization name'))
    .refine(value => characterCount(value) <= 64, t('Use at most 64 characters'))
    .refine(
      value => !markupOrUrl.test(value),
      t('Organization name cannot contain a URL or HTML')
    ),
  name: z
    .string()
    .trim()
    .min(1, t('Enter your name'))
    .refine(value => characterCount(value) <= 30, t('Use at most 30 characters'))
    .refine(value => !markupOrUrl.test(value), t('Name cannot contain a URL or HTML')),
  password: z
    .string()
    .refine(
      value => characterCount(value) >= 8,
      t('Use a password with at least 8 characters')
    )
    .refine(
      value => characterCount(value) <= 256,
      t('Use a password with at most 256 characters')
    )
    .refine(
      value => value === '' || /\P{Decimal_Number}/u.test(value),
      t('Use a password that is not entirely numeric')
    ),
  promoCode: z
    .string()
    .trim()
    .refine(
      value => characterCount(value) <= 64,
      t('Use a promo code with at most 64 characters')
    ),
  subscribe: z.boolean(),
  iAgree: z
    .boolean()
    .refine(value => value, t('You must agree to the terms to continue')),
});

const schema = signupDataSchema.extend({captchaProof: captchaProofSchema});
export type SignupValues = z.input<typeof schema>;

const defaultValues: SignupValues = {
  email: '',
  name: '',
  password: '',
  promoCode: '',
  subscribe: false,
  iAgree: false,
  dataStorageLocation: null,
  organizationName: '',
  captchaProof: null,
};

export const signupFormOptions = formOptions({
  ...defaultFormOptions,
  defaultValues,
  validators: {onDynamic: schema},
});
