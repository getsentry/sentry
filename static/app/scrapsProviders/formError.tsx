import {
  FormErrorContextProvider,
  type MappedFormError,
} from '@sentry/scraps/form/formErrorContext';

import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';

/**
 * Validation errors for fields that are not in the form have no input to show
 * them on. "This field is required." only makes sense with the field name.
 */
function getUnmatchedFieldMessage(error: RequestError): string | undefined {
  for (const [field, messages] of Object.entries(error.responseJSON ?? {})) {
    if (field === 'non_field_errors' || field === 'nonFieldErrors') {
      continue;
    }
    if (Array.isArray(messages) && typeof messages[0] === 'string') {
      return `${field}: ${messages[0]}`;
    }
  }
  return undefined;
}

const sentryFormErrorMapper = <TFormData,>(
  error: Error,
  formValues: TFormData,
  fallbackMessage: string
): MappedFormError<TFormData> | undefined => {
  if (!(error instanceof RequestError)) {
    return undefined;
  }

  const requestFieldErrors = requestErrorToFieldErrors(error, formValues);
  if (Object.keys(requestFieldErrors).length > 0) {
    return {fieldErrors: requestFieldErrors};
  }

  return {
    message: getRequestErrorUserMessage(
      error,
      getUnmatchedFieldMessage(error) ?? fallbackMessage
    ),
  };
};

export function SentryFormErrorProvider({children}: {children: React.ReactNode}) {
  return (
    <FormErrorContextProvider value={sentryFormErrorMapper}>
      {children}
    </FormErrorContextProvider>
  );
}
