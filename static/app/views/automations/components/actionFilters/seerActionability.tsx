import type {SelectValue} from '@sentry/scraps/select';

import {AutomationBuilderSelect} from 'sentry/components/workflowEngine/form/automationBuilderSelect';
import {t, tct} from 'sentry/locale';
import type {DataCondition} from 'sentry/types/workflowEngine/dataConditions';
import {useDataConditionNodeContext} from 'sentry/views/automations/components/dataConditionNodeContext';

const ACTIONABILITY_CHOICES = [
  {value: 'super_low', label: t('super low')},
  {value: 'low', label: t('low')},
  {value: 'medium', label: t('medium')},
  {value: 'high', label: t('high')},
  {value: 'super_high', label: t('super high')},
];

export function SeerActionabilityDetails({condition}: {condition: DataCondition}) {
  return tct('Seer actionability is at least [level]', {
    level:
      ACTIONABILITY_CHOICES.find(choice => choice.value === condition.comparison)
        ?.label ?? condition.comparison,
  });
}

export function SeerActionabilityNode() {
  const {condition, condition_id, onUpdate} = useDataConditionNodeContext();

  return tct('Seer actionability is at least [level]', {
    level: (
      <AutomationBuilderSelect
        name={`${condition_id}.comparison`}
        aria-label={t('Actionability')}
        value={condition.comparison}
        options={ACTIONABILITY_CHOICES}
        onChange={(option: SelectValue<string>) => onUpdate({comparison: option.value})}
      />
    ),
  });
}
