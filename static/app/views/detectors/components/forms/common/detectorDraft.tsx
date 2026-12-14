import {useCallback, useState} from 'react';
import {useDebouncedCallback} from '@tanstack/react-pacer';
import {parseAsJson, useQueryState} from 'nuqs';
import {z} from 'zod';

import {DEFAULT_DEBOUNCE_DURATION} from 'sentry/constants';
import {omit} from 'sentry/utils/object/omit';
import {useDetectorFormContext} from 'sentry/views/detectors/components/forms/context';

export type DetectorDraftSchema<TFormData> = z.ZodType<Partial<TFormData>>;

export function draftField<T extends z.ZodType>(schema: T) {
  return schema.optional().catch(undefined);
}

export const draftNumericString = z
  .string()
  .refine(value => value === '' || Number.isFinite(Number(value)));

const MAX_DRAFT_DESCRIPTION_LENGTH = 1024;

export const draftDescription = z
  .string()
  .transform(value => Array.from(value).slice(0, MAX_DRAFT_DESCRIPTION_LENGTH).join(''));

export const draftNumber = z.union([
  z.number(),
  z
    .string()
    .refine(value => value !== '' && Number.isFinite(Number(value)))
    .transform(Number),
]);

export const draftOptionalNumber = z.union([
  draftNumber,
  z.null(),
  z.literal('').transform(() => null),
]);

const parseAsDetectorDraft = parseAsJson(z.record(z.string(), z.unknown()));

export function useInitialDetectorDraft() {
  const [draft] = useQueryState('draft', parseAsDetectorDraft);
  const [initialDraft] = useState(draft);
  return initialDraft;
}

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
