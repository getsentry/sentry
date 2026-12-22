import {useFieldContext} from '@sentry/scraps/form/formContext';

export const useFieldId = () => {
  const field = useFieldContext();

  return field.form.formId + field.name;
};

export const useHintTextId = () => {
  const fieldId = useFieldId();

  return `${fieldId}-hint`;
};

export const useErrorId = () => {
  const fieldId = useFieldId();

  return `${fieldId}-error`;
};

/** Names the elements that describe the field. An error is read before the hint. */
export const useDescribedBy = () => {
  const field = useFieldContext();
  const hintTextId = useHintTextId();
  const errorId = useErrorId();

  return field.state.meta.isValid ? hintTextId : `${errorId} ${hintTextId}`;
};

export const useLabelId = () => {
  const fieldId = useFieldId();

  return `${fieldId}-label`;
};
