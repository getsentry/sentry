import {Stack} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import {
  DataConditionHandlerGroupType,
  type DataCondition,
} from 'sentry/types/workflowEngine/dataConditions';
import {AutomationBuilderConflictContext} from 'sentry/views/automations/components/automationBuilderConflictContext';
import {
  AutomationBuilderContext,
  createCondition,
  useAutomationBuilderReducer,
} from 'sentry/views/automations/components/automationBuilderContext';
import {AutomationBuilderErrorContext} from 'sentry/views/automations/components/automationBuilderErrorContext';
import {DataConditionNodeList} from 'sentry/views/automations/components/dataConditionNodeList';

const NO_CONFLICTS = {conflictReason: null, conflictingConditionGroups: {}};
const NO_ERRORS = {
  errors: {},
  mutationErrors: undefined,
  removeError: () => {},
  setErrors: () => {},
};

interface IssueFiltersProps {
  filters: DataCondition[];
  onChange: (filters: DataCondition[]) => void;
}

/**
 * The monitors alert builder's filter list, so automations offer every filter alerts do
 */
export function IssueFilters({filters, onChange}: IssueFiltersProps) {
  // The filter list reads the alert builder's contexts, but only uses them for alerts
  const builder = useAutomationBuilderReducer();

  return (
    <AutomationBuilderContext.Provider
      value={{...builder, showTriggerLogicTypeSelector: false}}
    >
      <AutomationBuilderErrorContext.Provider value={NO_ERRORS}>
        <AutomationBuilderConflictContext.Provider value={NO_CONFLICTS}>
          <Stack gap="md">
            <DataConditionNodeList
              handlerGroup={DataConditionHandlerGroupType.ACTION_FILTER}
              groupId="issue-filters"
              label={t('Add filter')}
              placeholder={t('Any issue')}
              conditions={filters}
              onAddRow={type => onChange([...filters, createCondition(type)])}
              onDeleteRow={id => onChange(filters.filter(filter => filter.id !== id))}
              updateCondition={(id, params) =>
                onChange(
                  filters.map(filter =>
                    filter.id === id
                      ? {
                          ...filter,
                          ...(params.comparison && {comparison: params.comparison}),
                          ...(params.type && {type: params.type}),
                        }
                      : filter
                  )
                )
              }
            />
          </Stack>
        </AutomationBuilderConflictContext.Provider>
      </AutomationBuilderErrorContext.Provider>
    </AutomationBuilderContext.Provider>
  );
}
