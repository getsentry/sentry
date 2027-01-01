import type * as React from 'react';
// eslint-disable-next-line no-restricted-imports
import {
  createFormHook,
  formOptions,
  revalidateLogic,
  type AnyFormApi,
  type DeepKeys,
} from '@tanstack/react-form';

import {Button, type ButtonProps} from '@sentry/scraps/button';
import {useDiagnostics} from '@sentry/scraps/diagnostics/context';
import {BaseField} from '@sentry/scraps/form/field/baseField';
import {CheckboxField} from '@sentry/scraps/form/field/checkboxField';
import {FieldMeta} from '@sentry/scraps/form/field/meta';
import {
  FormElementContext,
  fieldContext,
  formContext,
  useFormContext,
  useIsInsideFormElement,
} from '@sentry/scraps/form/formContext';
import {useFormErrorMapper} from '@sentry/scraps/form/formErrorContext';
import {FieldLayout} from '@sentry/scraps/form/layout';
import {FieldGroup} from '@sentry/scraps/form/layout/fieldGroup';
import {toast} from '@sentry/scraps/toast';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';

import {CheckboxGroupField} from './field/checkboxGroupField';
import {CompactSelectField} from './field/compactSelectField';
import {InputField} from './field/inputField';
import {NumberField} from './field/numberField';
import {PasswordField} from './field/passwordField';
import {RadioGroupField} from './field/radioGroupField';
import {RangeField} from './field/rangeField';
import {SecretField} from './field/secretField';
import {SelectAsyncField} from './field/selectAsyncField';
import {SelectField} from './field/selectField';
import {SwitchField} from './field/switchField';
import {TextAreaField} from './field/textAreaField';

export const defaultFormOptions = formOptions({
  onSubmitInvalid({
    formApi,
  }: {
    formApi: {formId: string; validateSync: (cause: 'submit') => unknown};
  }) {
    // TanStack bails out of submission as soon as a field-level validator fails,
    // before it ever runs the form-level (schema) validators. Fields validated
    // only by the schema would then show no error at all, so run them here.
    formApi.validateSync('submit');

    const InvalidInput = document.querySelector<HTMLInputElement>(
      `#${CSS.escape(formApi.formId)} [aria-invalid="true"]`
    );

    InvalidInput?.focus();
  },
  validationLogic: revalidateLogic({mode: 'submit', modeAfterSubmission: 'change'}),
});

const fieldComponents = {
  Base: BaseField,
  Checkbox: CheckboxField,
  CheckboxGroup: CheckboxGroupField,
  CompactSelect: CompactSelectField,
  Input: InputField,
  Number: NumberField,
  Password: PasswordField,
  RadioGroup: RadioGroupField,
  Range: RangeField,
  Secret: SecretField,
  Select: SelectField,
  SelectAsync: SelectAsyncField,
  Switch: SwitchField,
  TextArea: TextAreaField,
  Meta: FieldMeta,
  Layout: FieldLayout,
} as const;

export type BoundFieldComponents = typeof fieldComponents;

export const {
  useAppForm: useScrapsForm,
  withFieldGroup,
  withForm,
} = createFormHook({
  fieldComponents,
  formComponents: {FieldGroup, SubmitButton, ResetButton, AppForm},
  fieldContext,
  formContext,
});

function SubmitButton(props: ButtonProps) {
  const form = useFormContext();
  const isInsideForm = useIsInsideFormElement();
  return (
    <form.Subscribe selector={state => state.isSubmitting}>
      {isSubmitting => (
        <Button
          variant="primary"
          {...props}
          type="submit"
          form={isInsideForm ? undefined : form.formId}
          busy={isSubmitting || props.busy}
          disabled={isSubmitting || props.disabled}
        />
      )}
    </form.Subscribe>
  );
}

function ResetButton(props: ButtonProps) {
  const form = useFormContext();
  return (
    <form.Subscribe selector={state => state.isPristine}>
      {isPristine => (
        <Button
          {...props}
          disabled={props.disabled || isPristine}
          onClick={e => {
            form.reset();
            props.onClick?.(e);
          }}
        />
      )}
    </form.Subscribe>
  );
}

interface AppFormProps {
  children: React.ReactNode;
  form: AnyFormApi;
  /**
   * Says what failed when `onSubmit` rejects, as a full sentence such as
   * "Unable to create team." The reason from the server is shown after it.
   */
  submitErrorMessage?: string;
}

function AppForm({children, form, submitErrorMessage}: AppFormProps) {
  return (
    <formContext.Provider value={form}>
      <FormWrapper submitErrorMessage={submitErrorMessage}>{children}</FormWrapper>
    </formContext.Provider>
  );
}

function FormWrapper({
  children,
  submitErrorMessage,
}: Pick<AppFormProps, 'children' | 'submitErrorMessage'>) {
  const form = useFormContext();
  const {t} = useTranslation();
  const mapFormError = useFormErrorMapper();
  const diagnostics = useDiagnostics();

  const handleSubmitError = (error: Error) => {
    const fallbackMessage = submitErrorMessage ?? t('Failed to save');
    const mappedError = mapFormError(error, form.state.values, fallbackMessage);

    if (!mappedError) {
      // Not an error the app knows how to explain, so it is likely a bug in `onSubmit`.
      diagnostics.captureException(error);
      toast.error(fallbackMessage);
      return;
    }

    if ('fieldErrors' in mappedError) {
      setFieldErrors(form, mappedError.fieldErrors);
      return;
    }

    toast.error(
      submitErrorMessage && mappedError.message !== submitErrorMessage
        ? `${submitErrorMessage} ${mappedError.message}`
        : mappedError.message
    );
  };

  return (
    <form
      noValidate
      data-test-id={form.formId}
      id={form.formId}
      style={{width: '100%'}}
      onSubmit={e => {
        e.preventDefault();
        form.handleSubmit().catch(handleSubmitError);
      }}
    >
      <FormElementContext.Provider value>{children}</FormElementContext.Provider>
    </form>
  );
}

/** @public */
export {formOptions} from '@tanstack/react-form'; // eslint-disable-line no-restricted-imports

/**
 * Type for field errors that can be set after form submission (e.g., from backend validation).
 * Keys are constrained to valid field paths (including nested paths like 'address.city').
 */
export type FieldErrors<TFormData> = Partial<
  Record<DeepKeys<TFormData>, {message: string}>
>;

/**
 * Infers the form data type from a form API instance.
 */
type InferFormData<T> = T extends {state: {values: infer D}} ? D : never;

/**
 * Sets field errors on a form after submission (e.g., from backend validation).
 * This provides a type-safe way to set errors on specific fields.
 *
 * @returns `true` if field errors were set, or `false` if the object was empty.
 *
 * @example
 * ```tsx
 * setFieldErrors(formApi, {
 *   firstName: { message: 'This name is already taken' },
 *   'address.city': { message: 'City not found' },
 * });
 * ```
 */
export function setFieldErrors<
  TForm extends {setErrorMap: (...args: any[]) => unknown; state: {values: unknown}},
>(formApi: TForm, errors: FieldErrors<InferFormData<TForm>>): boolean {
  if (Object.keys(errors).length === 0) {
    return false;
  }

  formApi.setErrorMap({onSubmit: {fields: errors}});
  return true;
}
