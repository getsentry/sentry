import {useId, useState} from 'react';
import {IconPlay} from '@sentry/icons/play';

import {Button, LinkButton} from '@sentry/scraps/button';
import {useStore} from '@sentry/scraps/form';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Heading} from '@sentry/scraps/text';

import {EnvironmentPageFilter} from 'sentry/components/pageFilters/environment/environmentPageFilter';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {useClassifierPreview} from 'sentry/views/classifiers/hooks/useClassifierPreview';
import type {useCustomPromptForm} from 'sentry/views/classifiers/hooks/useCustomPromptForm';
import type {ClassifierDataset, PrebuiltClassifier} from 'sentry/views/classifiers/types';
import {getClassifiersPath} from 'sentry/views/classifiers/utils';

import {ClassifierPicker} from './classifierPicker';
import {ClassifierPreviewResults} from './classifierPreviewResults';
import {ClassifierProjectSelect} from './classifierProjectSelect';
import {CustomPromptField} from './customPromptField';
import {WizardBody, WizardFooter, WizardStep} from './wizardLayout';

export interface ClassifierFiltersStepProps {
  customPromptForm: ReturnType<typeof useCustomPromptForm>['form'];
  dataset: ClassifierDataset;
  filters: React.ReactNode;
  isCustom: boolean;
  onNext: () => void;
  onPreview: () => void;
  onSelectCustom: () => void;
  onSelectPrebuilt: (prebuilt: PrebuiltClassifier) => void;
  prebuilt: PrebuiltClassifier | null;
  preview: ReturnType<typeof useClassifierPreview>;
  resetParamsOnProjectChange?: string[];
}

export function ClassifierFiltersStep({
  customPromptForm,
  dataset,
  filters,
  isCustom,
  onNext,
  onPreview,
  onSelectCustom,
  onSelectPrebuilt,
  prebuilt,
  preview,
  resetParamsOnProjectChange,
}: ClassifierFiltersStepProps) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const [lastClicked, setLastClicked] = useState<'next' | 'preview'>();
  const hasProject = selection.projects.length === 1;
  const pickerHeadingId = useId();
  const isCompiling = useStore(customPromptForm.store, state => state.isSubmitting);
  const hasCustomPrompt = useStore(
    customPromptForm.store,
    state => state.values.naturalLanguagePrompt.trim().length > 0
  );
  const hasClassifier = isCustom || !!prebuilt;
  const previewDisabledReason = isCustom
    ? t('Write a custom prompt to preview it')
    : t('Select a classifier to preview it');
  const canPreview = isCustom ? hasCustomPrompt : !!prebuilt;

  return (
    <WizardStep>
      <WizardBody maxWidth="1088px">
        <Container borderColor="primary" radius="md" padding="xl" inert={isCompiling}>
          <Stack gap="xl">
            <Stack gap="md">
              <Heading as="h2" size="md">
                {t('Filter conversations')}
              </Heading>
              <Flex gap="md" align="center" wrap="wrap">
                <ClassifierProjectSelect resetParams={resetParamsOnProjectChange} />
                <EnvironmentPageFilter />
                {filters}
              </Flex>
            </Stack>
            <Stack gap="md">
              <Heading as="h2" size="md" id={pickerHeadingId}>
                {t('What should it detect?')}
              </Heading>
              <ClassifierPicker
                aria-labelledby={pickerHeadingId}
                dataset={dataset}
                isCustom={isCustom}
                selectedKey={prebuilt?.key}
                onSelectCustom={onSelectCustom}
                onSelectPrebuilt={onSelectPrebuilt}
              />
            </Stack>
            {isCustom && <CustomPromptField form={customPromptForm} />}
            <Flex justify="end">
              <Button
                icon={<IconPlay />}
                busy={preview.isPending || (isCompiling && lastClicked === 'preview')}
                disabled={!hasProject || !canPreview || isCompiling || preview.isPending}
                tooltipProps={{title: canPreview ? undefined : previewDisabledReason}}
                onClick={() => {
                  setLastClicked('preview');
                  onPreview();
                }}
              >
                {preview.isIdle ? t('Preview') : t('Re-run Preview')}
              </Button>
            </Flex>
          </Stack>
        </Container>
        <ClassifierPreviewResults preview={preview} />
      </WizardBody>
      <WizardFooter step={1}>
        <LinkButton to={getClassifiersPath(organization.slug)}>{t('Back')}</LinkButton>
        <Button
          variant="primary"
          busy={isCompiling && lastClicked === 'next'}
          disabled={!hasProject || !hasClassifier || isCompiling}
          tooltipProps={{
            title: hasClassifier ? undefined : t('Select a classifier to continue'),
          }}
          onClick={() => {
            setLastClicked('next');
            onNext();
          }}
        >
          {t('Next')}
        </Button>
      </WizardFooter>
    </WizardStep>
  );
}
