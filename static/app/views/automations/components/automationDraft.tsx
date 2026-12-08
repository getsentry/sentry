import {useEffect, useEffectEvent, useRef, useState} from 'react';
import {uuid4} from '@sentry/core';
import {useDebouncedCallback} from '@tanstack/react-pacer';
import {parseAsJson, useQueryState} from 'nuqs';
import {z} from 'zod';

import type {FormModel} from 'sentry/components/forms/model';
import {DEFAULT_DEBOUNCE_DURATION} from 'sentry/constants';
import {ActionTarget, ActionType} from 'sentry/types/workflowEngine/actions';
import type {NewAutomationDataConditionGroup} from 'sentry/types/workflowEngine/automations';
import {
  DataConditionGroupLogicType,
  DataConditionType,
  type DataConditionGroup,
} from 'sentry/types/workflowEngine/dataConditions';
import {useIsMountedRef} from 'sentry/utils/useIsMountedRef';

import type {AutomationBuilderState} from './automationBuilderContext';
import {assignSubfilterIds, stripDataConditionGroupId} from './automationFormData';

/**
 * In-progress state of the new alert form, kept in the `?draft=` URL param so a
 * half-built alert can be shared or linked to with a link.
 */
export interface AutomationDraft {
  actionFilters?: NewAutomationDataConditionGroup[];
  allProjects?: boolean;
  detectorIds?: string[];
  environment?: string | null;
  frequency?: number | null;
  projectIds?: string[];
  triggers?: NewAutomationDataConditionGroup;
}

function draftField<T extends z.ZodType>(schema: T) {
  return schema.optional().catch(undefined);
}

const conditionSchema = z.object({
  type: z.enum(DataConditionType),
  comparison: z.any(),
  conditionResult: z.any().optional(),
});

const actionSchema = z.object({
  type: z.enum(ActionType),
  config: z.looseObject({
    targetDisplay: z.string().nullable(),
    targetIdentifier: z.string().nullable(),
    targetType: z.enum(ActionTarget).nullable(),
  }),
  data: z.record(z.string(), z.any()),
  integrationId: z.string().optional(),
  // Draft actions are always new, so they start active.
  status: z.literal('active').catch('active'),
});

const conditionGroupSchema = z.object({
  logicType: z.enum(DataConditionGroupLogicType),
  conditions: z.array(conditionSchema),
  actions: z.array(actionSchema).optional(),
});

const automationDraftSchema: z.ZodType<AutomationDraft> = z.object({
  actionFilters: draftField(z.array(conditionGroupSchema)),
  allProjects: draftField(z.boolean()),
  detectorIds: draftField(z.array(z.string())),
  environment: draftField(z.string().nullable()),
  frequency: draftField(z.number().nullable()),
  projectIds: draftField(z.array(z.string())),
  triggers: draftField(conditionGroupSchema),
});

export const parseAsAutomationDraft = parseAsJson(automationDraftSchema);

function assignGroupIds(
  group: NewAutomationDataConditionGroup,
  id: string
): DataConditionGroup {
  return {
    ...group,
    id,
    conditions: group.conditions.map(condition => ({
      conditionResult: true,
      ...condition,
      id: uuid4(),
    })),
    actions: group.actions?.map(action => ({...action, id: uuid4()})),
  };
}

/**
 * Builder state from a draft, with the IDs the builder needs to edit it.
 */
export function getDraftBuilderState(
  draft: AutomationDraft | null
): AutomationBuilderState | undefined {
  if (!draft?.triggers || !draft.actionFilters) {
    return undefined;
  }
  return {
    triggers: assignGroupIds(draft.triggers, 'when'),
    actionFilters: assignSubfilterIds(
      draft.actionFilters.map(group => assignGroupIds(group, uuid4()))
    ),
  };
}

function getAutomationDraft(
  formModel: FormModel,
  state: AutomationBuilderState
): AutomationDraft {
  return automationDraftSchema.parse({
    allProjects: formModel.getValue('allProjects'),
    projectIds: formModel.getValue('projectIds'),
    detectorIds: formModel.getValue('detectorIds'),
    environment: formModel.getValue('environment'),
    frequency: formModel.getValue('frequency'),
    triggers: stripDataConditionGroupId(state.triggers),
    actionFilters: state.actionFilters.map(stripDataConditionGroupId),
  });
}

/**
 * The draft the page was opened with. Later edits to the URL don't change it.
 */
export function useInitialAutomationDraft() {
  const [draft] = useQueryState('draft', parseAsAutomationDraft);
  const [initialDraft] = useState(draft);
  return initialDraft;
}

/**
 * Writes the form and builder back to the `?draft=` URL param as they change.
 * Returns the form's field change handler.
 */
export function useSyncAutomationDraft(
  formModel: FormModel,
  state: AutomationBuilderState
) {
  const [, setDraft] = useQueryState('draft', parseAsAutomationDraft);
  const [initialState] = useState(state);
  // The form keeps its first field change handler, so it reads the builder from here.
  const stateRef = useRef(state);
  const isMountedRef = useIsMountedRef();

  const writeDraft = useDebouncedCallback(
    () => setDraft(getAutomationDraft(formModel, stateRef.current)),
    {wait: DEFAULT_DEBOUNCE_DURATION}
  );

  const onBuilderChange = useEffectEvent(() => {
    stateRef.current = state;
    writeDraft();
  });

  useEffect(() => {
    if (state !== initialState) {
      onBuilderChange();
    }
  }, [state, initialState]);

  return () => {
    // Skip values set while the form mounts, so opening it doesn't write a draft.
    if (isMountedRef.current) {
      writeDraft();
    }
  };
}
