import {useState} from 'react';

import {useClassifierForm} from 'sentry/views/classifiers/hooks/useClassifierForm';

import {ClassifierDetailsStep} from './classifierDetailsStep';
import {
  ClassifierFiltersStep,
  type ClassifierFiltersStepProps,
} from './classifierFiltersStep';

interface ClassifierWizardProps extends Omit<
  ClassifierFiltersStepProps,
  | 'customPromptForm'
  | 'isCustom'
  | 'onNext'
  | 'onPreview'
  | 'onSelectCustom'
  | 'onSelectPrebuilt'
  | 'prebuilt'
  | 'preview'
> {
  filterQuery: string;
}

export function ClassifierWizard({
  dataset,
  filterQuery,
  ...filtersStepProps
}: ClassifierWizardProps) {
  const [step, setStep] = useState(1);
  const {
    customPromptForm,
    goToDetails,
    isCustom,
    prebuilt,
    preview,
    runPreview,
    selectCustom,
    selectPrebuilt,
    ...detailsStepProps
  } = useClassifierForm({dataset, filterQuery, onStepChange: setStep});

  if (step === 1) {
    return (
      <ClassifierFiltersStep
        {...filtersStepProps}
        dataset={dataset}
        customPromptForm={customPromptForm}
        isCustom={isCustom}
        prebuilt={prebuilt}
        preview={preview}
        onNext={goToDetails}
        onPreview={runPreview}
        onSelectCustom={selectCustom}
        onSelectPrebuilt={selectPrebuilt}
      />
    );
  }

  return (
    <ClassifierDetailsStep
      {...detailsStepProps}
      dataset={dataset}
      onBack={() => setStep(1)}
    />
  );
}
