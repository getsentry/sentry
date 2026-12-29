import {useEffect, useRef, useState} from 'react';
import {useLocation} from 'react-router';
import {uuid4} from '@sentry/core';
import {observer} from 'mobx-react-lite';
import {useQueryState} from 'nuqs';

import type {FormModel} from 'sentry/components/forms/model';
import type {NewAutomationDataConditionGroup} from 'sentry/types/workflowEngine/automations';
import type {DataConditionGroup} from 'sentry/types/workflowEngine/dataConditions';
import {
  automationDraftSchema,
  loadAutomationDraftParams,
  parseAsAutomationDraft,
  serializeAutomationDraftParams,
  type AutomationDraft,
} from 'sentry/views/automations/automationDraftParams';

import {useAutomationFormContext} from './forms/context';
import {
  useAutomationBuilderContext,
  useAutomationBuilderReducer,
  type AutomationBuilderState,
} from './automationBuilderContext';
import {assignSubfilterIds, stripDataConditionGroupId} from './automationFormData';

// Match the safe URL length used by nuqs, including the path and other query params.
const MAX_DRAFT_URL_LENGTH = 2000;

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
function getDraftBuilderState(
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

export function useAutomationDraft() {
  const {search} = useLocation();
  // Only seed the form on mount. URL updates omit private fields and must never
  // replace the values being edited.
  const [initialParams] = useState(() => loadAutomationDraftParams(search));
  const [initialBuilderState] = useState(() => getDraftBuilderState(initialParams.draft));
  const {state, actions} = useAutomationBuilderReducer(initialBuilderState);
  return {initialParams, state, actions};
}

/** The model and builder reducer update independently. Save their committed state together. */
export const AutomationDraftSync = observer(function AutomationDraftSync({
  model,
}: {
  model: FormModel;
}) {
  const [, setDraft] = useQueryState('draft', parseAsAutomationDraft);
  const {pathname, search, hash} = useLocation();
  const {state} = useAutomationBuilderContext();
  const {hasSetAutomationName} = useAutomationFormContext();
  const {name, ...fields} = model.getData();
  const draft = automationDraftSchema.parse({
    ...fields,
    name: hasSetAutomationName ? name : undefined,
    triggers: stripDataConditionGroupId(state.triggers),
    actionFilters: state.actionFilters.map(stripDataConditionGroupId),
  });

  const lastDraft = useRef(draft);
  useEffect(() => {
    // Skip the initial render and changes to fields excluded from the URL.
    if (parseAsAutomationDraft.eq(lastDraft.current, draft)) {
      return;
    }
    lastDraft.current = draft;

    // Don't leave a stale draft in the URL if the latest edits no longer fit.
    const url = new URL(pathname + hash, window.location.origin);
    url.search = serializeAutomationDraftParams(search, {draft});
    setDraft(url.href.length > MAX_DRAFT_URL_LENGTH ? null : draft);
  }, [draft, setDraft, pathname, search, hash]);

  return null;
});
