import {useCallback, useState} from 'react';
import {useDebouncedCallback} from '@tanstack/react-pacer';
import {useQueryState} from 'nuqs';

import {DEFAULT_DEBOUNCE_DURATION} from 'sentry/constants';
import {omit} from 'sentry/utils/object/omit';
import {
  parseAsDetectorDraft,
  type DetectorDraftSchema,
} from 'sentry/views/detectors/components/forms/common/detectorDraft';
import {useDetectorFormContext} from 'sentry/views/detectors/components/forms/context';

export function useDetectorDraft<TFormData extends {name: string}>(
  schema: DetectorDraftSchema<TFormData> | undefined
) {
  const {getHasSetDetectorName} = useDetectorFormContext();
  const [draft, setDraft] = useQueryState('draft', parseAsDetectorDraft);
  const [initialValues] = useState(() =>
    draft && schema ? schema.parse(draft) : undefined
  );

  const writeDraft = useDebouncedCallback(
    (values: TFormData, draftSchema: DetectorDraftSchema<TFormData>) => {
      const parsed = draftSchema.parse(values);
      setDraft(getHasSetDetectorName() ? parsed : omit(parsed, ['name']));
    },
    {wait: DEFAULT_DEBOUNCE_DURATION}
  );

  const onChange = useCallback(
    (values: TFormData, previous: TFormData) => {
      if (
        schema &&
        (getHasSetDetectorName() ||
          Object.entries(values).some(
            ([key, value]) => key !== 'name' && value !== previous[key as keyof TFormData]
          ))
      ) {
        writeDraft(values, schema);
      }
    },
    [schema, getHasSetDetectorName, writeDraft]
  );

  return {initialValues, onChange};
}
