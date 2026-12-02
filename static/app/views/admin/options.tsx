import {z} from 'zod';

import {t} from 'sentry/locale';

export type OptionValue = string | boolean;

/**
 * Field metadata the `/internal/options/` endpoint returns for each option.
 */
type OptionFieldMeta = {
  allowEmpty: boolean;
  disabled: boolean;
  isSet: boolean;
  required: boolean;
  disabledReason?: string | null;
};

/**
 * One option as the `/internal/options/` endpoint returns it.
 */
export type OptionResponse = {
  field: OptionFieldMeta;
  value?: OptionValue | number | null;
};

export function isOptionRequired(option: OptionResponse | undefined) {
  return Boolean(option?.field.required && !option.field.allowEmpty);
}

export function getStringValue(option: OptionResponse | undefined, fallback = '') {
  return String(option?.value ?? fallback);
}

export function getBooleanValue(option: OptionResponse | undefined, fallback = false) {
  return Boolean(option?.value ?? fallback);
}

/**
 * Option keys contain dots, which the form treats as nested paths.
 */
export function toFieldName(key: string) {
  return key.replaceAll('.', '_');
}

function withRequired(format: z.ZodType<string, string>, required: boolean) {
  if (!required) {
    return format.or(z.literal(''));
  }
  return z
    .string()
    .transform(value => value.trim())
    .pipe(format);
}

export function urlSchema(required: boolean) {
  return withRequired(
    z.url({protocol: /^https?$/, error: t('Enter a valid HTTP or HTTPS URL')}),
    required
  );
}

export function emailSchema(required: boolean) {
  return withRequired(
    z.email({pattern: z.regexes.html5Email, error: t('Enter a valid email address')}),
    required
  );
}

export function textSchema(required: boolean) {
  return withRequired(z.string().min(1, t('Enter a value')), required);
}
