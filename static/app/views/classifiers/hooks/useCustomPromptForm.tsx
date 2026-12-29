import {useMutation} from '@tanstack/react-query';
import {z} from 'zod';

import {
  defaultFormOptions,
  formOptions,
  setFieldErrors,
  useScrapsForm,
} from '@sentry/scraps/form';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';
import {useOrganization} from 'sentry/utils/useOrganization';
import {CUSTOM_PROMPT_MAX_LENGTH} from 'sentry/views/classifiers/constants';
import type {ClassifierDataset, CompiledClassifier} from 'sentry/views/classifiers/types';

const customPromptSchema = z.object({
  naturalLanguagePrompt: z
    .string()
    .trim()
    .min(1, t('Describe what the classifier should match'))
    .max(
      CUSTOM_PROMPT_MAX_LENGTH,
      t('Use at most %s characters', CUSTOM_PROMPT_MAX_LENGTH)
    ),
});

interface CustomPromptSubmitMeta {
  onReady: (compiled: CompiledClassifier) => void;
}

const DEFAULT_SUBMIT_META: CustomPromptSubmitMeta = {onReady: () => {}};

export const customPromptFormOptions = formOptions({
  ...defaultFormOptions,
  onSubmitMeta: DEFAULT_SUBMIT_META,
  defaultValues: {naturalLanguagePrompt: ''},
  validators: {onDynamic: customPromptSchema},
});

type CompilePayload = z.output<typeof customPromptSchema> & {
  dataset: ClassifierDataset;
  project: number;
};

function getCompileErrorMessage(error: unknown) {
  if (error instanceof RequestError) {
    const rejection = requestErrorToFieldErrors(error, {naturalLanguagePrompt: ''})
      .naturalLanguagePrompt?.message;
    if (rejection) {
      const explanation = error.responseJSON?.explanation;
      return typeof explanation === 'string' ? `${rejection} ${explanation}` : rejection;
    }
  }
  return getRequestErrorUserMessage(error, t('Failed to check the custom prompt'));
}

interface UseCustomPromptFormOptions {
  dataset: ClassifierDataset;
  onCompiled: (compiled: CompiledClassifier) => void;
}

export function useCustomPromptForm({dataset, onCompiled}: UseCustomPromptFormOptions) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const {
    data: compiled,
    variables: compiledPayload,
    mutateAsync: compile,
    reset: discardCompiled,
  } = useMutation({
    mutationFn: (data: CompilePayload) =>
      fetchMutation<CompiledClassifier>({
        url: getApiUrl('/organizations/$organizationIdOrSlug/classifiers/compile/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        method: 'POST',
        data,
      }),
  });

  const form = useScrapsForm({
    ...customPromptFormOptions,
    onSubmit: async ({value, formApi, meta}) => {
      const project = selection.projects[0];
      if (project === undefined) {
        return;
      }

      const {naturalLanguagePrompt} = customPromptSchema.parse(value);
      const isCompiled =
        compiled &&
        compiledPayload.naturalLanguagePrompt === naturalLanguagePrompt &&
        compiledPayload.project === project;
      if (isCompiled) {
        meta.onReady(compiled);
        return;
      }
      let newlyCompiled: CompiledClassifier;
      try {
        newlyCompiled = await compile({dataset, naturalLanguagePrompt, project});
      } catch (error) {
        setFieldErrors(formApi, {
          naturalLanguagePrompt: {message: getCompileErrorMessage(error)},
        });
        return;
      }
      onCompiled(newlyCompiled);
      meta.onReady(newlyCompiled);
    },
  });

  const submit = (onReady: CustomPromptSubmitMeta['onReady']) => {
    // TanStack Form blocks submitting an unchanged value while it still has a server error.
    form.setErrorMap({onSubmit: {fields: {}}});
    form.handleSubmit({onReady});
  };

  return {compiled, discardCompiled, form, submit};
}
