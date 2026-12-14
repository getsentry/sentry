import {useCallback, useState} from 'react';
import {useDebouncedCallback} from '@tanstack/react-pacer';
import {parseAsJson, useQueryState} from 'nuqs';
import {z} from 'zod';

import {DEFAULT_DEBOUNCE_DURATION} from 'sentry/constants';
import {omit} from 'sentry/utils/object/omit';
import {useDetectorFormContext} from 'sentry/views/detectors/components/forms/context';

export type DetectorDraftSchema<TFormData> = z.ZodType<Partial<TFormData>>;

const parseAsDetectorDraft = parseAsJson(z.record(z.string(), z.unknown()));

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
