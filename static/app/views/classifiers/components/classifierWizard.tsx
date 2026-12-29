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
  | 'onSelectCustom'
  | 'onSelectPrebuilt'
  | 'prebuilt'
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
    isCustom,
    prebuilt,
    selectCustom,
    selectPrebuilt,
    submitCustomPrompt,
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
        onNext={isCustom ? submitCustomPrompt : () => setStep(2)}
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
