import {useState} from 'react';
import {useNavigate} from 'react-router';
import {parseAsString, useQueryState} from 'nuqs';
import {z} from 'zod';

import {defaultFormOptions, setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
import {toast} from '@sentry/scraps/toast';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {
  ClassifierDataset,
  CompiledClassifier,
  PrebuiltClassifier,
} from 'sentry/views/classifiers/types';
import {getClassifierDetailPath} from 'sentry/views/classifiers/utils';
import {useCanEditDetector} from 'sentry/views/detectors/utils/useCanEditDetector';

import {useCreateClassifier} from './useCreateClassifier';
import {
  classifierMonitorSchema,
  getDefaultMonitorSettings,
  useCreateClassifierMonitor,
} from './useCreateClassifierMonitor';
import {useCustomPromptForm} from './useCustomPromptForm';
import {usePrebuiltClassifiers} from './usePrebuiltClassifiers';

const classifierDetailsSchema = z.object({
  name: z.string().trim().min(1, t('Classifier title is required')).max(256),
  resultAttribute: z
    .string()
    .trim()
    .min(1, t('Attribute name is required'))
    .max(256)
    .regex(
      /^[a-z0-9_]+(\.[a-z0-9_]+)*$/,
      t('Use lowercase letters, numbers, and underscores, separated by dots')
    ),
  hasMonitor: z.boolean(),
  monitor: classifierMonitorSchema,
});

interface UseClassifierFormOptions {
  dataset: ClassifierDataset;
  filterQuery: string;
  onStepChange: (step: number) => void;
}

export function useClassifierForm({
  dataset,
  filterQuery,
  onStepChange,
}: UseClassifierFormOptions) {
  const organization = useOrganization();
  const navigate = useNavigate();
  const {selection} = usePageFilters();

  const [prebuiltKey, setPrebuiltKey] = useQueryState(
    'prebuilt',
    parseAsString.withOptions({history: 'replace'})
  );
  const [isCustom, setIsCustom] = useState(false);
  const {data: prebuiltClassifiers} = usePrebuiltClassifiers(dataset);
  const prebuilt = prebuiltClassifiers?.find(({key}) => key === prebuiltKey) ?? null;
  const createClassifier = useCreateClassifier();
  const {createMonitor, ...monitorProps} = useCreateClassifierMonitor();
  const canEditDetector = useCanEditDetector({
    detectorType: 'metric_issue',
    projectId: selection.projects[0]?.toString() ?? null,
  });
  const canCreateMonitor = canEditDetector && prebuilt?.binaryThreshold !== null;

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {
      name: prebuilt?.name ?? '',
      resultAttribute: prebuilt?.resultAttribute ?? '',
      hasMonitor: false,
      monitor: getDefaultMonitorSettings(dataset),
    },
    validators: {onDynamic: classifierDetailsSchema},
    onSubmit: async ({value, formApi}) => {
      const project = selection.projects[0];
      const source = isCustom
        ? compiled && {compileId: compiled.compileId}
        : prebuilt && {prebuiltClassifierKey: prebuilt.key};
      if (!source || project === undefined) {
        return;
      }

      const {hasMonitor, monitor, ...details} = classifierDetailsSchema.parse(value);
      try {
        const classifier = await createClassifier.mutateAsync({
          ...details,
          dataset,
          filterQuery,
          ...source,
          project,
        });
        toast.success(t('Classifier created'));
        if (canCreateMonitor && hasMonitor) {
          // A failure shows its own error, and alerts can be set up later on the classifier page.
          await createMonitor(classifier, monitor).catch(() => {});
        }
        navigate(getClassifierDetailPath(organization.slug, classifier.id));
      } catch (error) {
        if (error instanceof RequestError && error.responseJSON?.compileId) {
          discardCompiled();
          onStepChange(1);
          toast.error(t('Your custom prompt has expired. Continue to check it again.'));
          return;
        }
        const fieldErrors =
          error instanceof RequestError
            ? requestErrorToFieldErrors(error, formApi.state.values)
            : {};
        if (Object.keys(fieldErrors).length > 0) {
          setFieldErrors(formApi, fieldErrors);
        } else {
          toast.error(t('Failed to create classifier'));
        }
      }
    },
  });

  const prefillDetails = ({
    name,
    resultAttribute,
  }: CompiledClassifier | PrebuiltClassifier) => {
    form.setFieldValue('name', name);
    form.setFieldValue('resultAttribute', resultAttribute);
  };

  const {
    compiled,
    discardCompiled,
    form: customPromptForm,
    submit: submitCustomPrompt,
  } = useCustomPromptForm({
    dataset,
    onCompiled: prefillDetails,
    onNext: () => onStepChange(2),
  });

  const selectPrebuilt = (nextPrebuilt: PrebuiltClassifier) => {
    setIsCustom(false);
    setPrebuiltKey(nextPrebuilt.key);
    prefillDetails(nextPrebuilt);
  };

  const selectCustom = () => {
    setIsCustom(true);
    setPrebuiltKey(null);
    if (compiled) {
      prefillDetails(compiled);
    }
  };

  return {
    canCreateMonitor,
    customPromptForm,
    form,
    isCustom,
    prebuilt,
    selectCustom,
    selectPrebuilt,
    submitCustomPrompt,
    ...monitorProps,
  };
}
