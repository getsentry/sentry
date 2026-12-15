import {useState} from 'react';

import {Button} from '@sentry/scraps/button';
import {Checkbox} from '@sentry/scraps/checkbox';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {t} from 'sentry/locale';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {useChecklistData} from 'sentry/views/onboarding/checklistWorkflow/checklistDataContext';
import {ChecklistStep} from 'sentry/views/onboarding/checklistWorkflow/checklistLayout';
import type {ChecklistProduct} from 'sentry/views/onboarding/checklistWorkflow/getPlatformProducts';

export function ProductsStep() {
  const {availableProducts} = useChecklistData();
  const {selections, submitProducts} = useChecklistSelections();
  // Ticks are a draft until submit, so they stay local instead of in the
  // selections context.
  const [checked, setChecked] = useState<ChecklistProduct[]>(
    () => selections.products ?? availableProducts
  );

  if (availableProducts.length === 0) {
    return (
      <ChecklistStep title={t('Choose features')}>
        <Text variant="muted">{t('Pick a framework first.')}</Text>
      </ChecklistStep>
    );
  }

  return (
    <ChecklistStep
      title={t('Choose features')}
      description={t('Error monitoring is always included.')}
      footerEnd={
        <Button
          variant="primary"
          onClick={() =>
            submitProducts(
              availableProducts.filter(
                product =>
                  product === ProductSolution.ERROR_MONITORING ||
                  checked.includes(product)
              )
            )
          }
        >
          {t('Submit')}
        </Button>
      }
    >
      <Stack gap="sm">
        {availableProducts.map(product => {
          // Error monitoring is what every install sets up.
          const isRequired = product === ProductSolution.ERROR_MONITORING;
          return (
            <Flex key={product} as="label" gap="sm" align="center">
              <Checkbox
                checked={isRequired || checked.includes(product)}
                disabled={isRequired}
                onChange={event =>
                  setChecked(current =>
                    event.target.checked
                      ? [...current, product]
                      : current.filter(item => item !== product)
                  )
                }
              />
              <Text bold={false}>{product}</Text>
            </Flex>
          );
        })}
      </Stack>
    </ChecklistStep>
  );
}
