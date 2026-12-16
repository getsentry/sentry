import {parseAsString, useQueryState} from 'nuqs';
import {z} from 'zod';

import {defaultFormOptions, setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
import {toast} from '@sentry/scraps/toast';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {ClassifierDataset, PrebuiltClassifier} from 'sentry/views/classifiers/types';
import {getClassifierDetailPath} from 'sentry/views/classifiers/utils';
import {useCanEditDetector} from 'sentry/views/detectors/utils/useCanEditDetector';

import {useCreateClassifier} from './useCreateClassifier';
import {
  classifierMonitorSchema,
  getDefaultMonitorSettings,
  useCreateClassifierMonitor,
} from './useCreateClassifierMonitor';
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
}

export function useClassifierForm({dataset, filterQuery}: UseClassifierFormOptions) {
  const organization = useOrganization();
  const navigate = useNavigate();
  const {selection} = usePageFilters();

  const [prebuiltKey, setPrebuiltKey] = useQueryState(
    'prebuilt',
    parseAsString.withOptions({history: 'replace'})
  );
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
      if (!prebuilt || project === undefined) {
        return;
      }

      const {hasMonitor, monitor, ...details} = classifierDetailsSchema.parse(value);
      try {
        const classifier = await createClassifier.mutateAsync({
          ...details,
          dataset,
          filterQuery,
          prebuiltClassifierKey: prebuilt.key,
          project,
        });
        toast.success(t('Classifier created'));
        if (canCreateMonitor && hasMonitor) {
          // A failure shows its own error, and alerts can be set up later on the classifier page.
          await createMonitor(classifier, monitor).catch(() => {});
        }
        navigate(getClassifierDetailPath(organization.slug, classifier.id));
      } catch (error) {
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

  const selectPrebuilt = (nextPrebuilt: PrebuiltClassifier) => {
    setPrebuiltKey(nextPrebuilt.key);
    form.setFieldValue('name', nextPrebuilt.name);
    form.setFieldValue('resultAttribute', nextPrebuilt.resultAttribute);
  };

  return {canCreateMonitor, form, prebuilt, selectPrebuilt, ...monitorProps};
}
