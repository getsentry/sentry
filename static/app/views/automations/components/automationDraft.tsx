import {useEffect, useMemo, useRef, useState} from 'react';
import {useLocation} from 'react-router';
import {uuid4} from '@sentry/core';
import {useQueryState} from 'nuqs';

import {Alert} from '@sentry/scraps/alert';

import {useFormField} from 'sentry/components/workflowEngine/form/useFormField';
import {t} from 'sentry/locale';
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

/** Sync committed form and builder edits. nuqs batches and rate-limits URL writes. */
export function AutomationDraftSync() {
  const [, setDraft] = useQueryState('draft', parseAsAutomationDraft);
  const {state} = useAutomationBuilderContext();
  const {hasSetAutomationName} = useAutomationFormContext();
  const name = useFormField<string>('name');
  const customName = hasSetAutomationName ? name : undefined;
  const allProjects = useFormField<boolean>('allProjects');
  const specificMonitors = useFormField<boolean>('specificMonitors');
  const projectIds = useFormField<string[]>('projectIds');
  const detectorIds = useFormField<string[]>('detectorIds');
  const environment = useFormField<string | null>('environment');
  const frequency = useFormField<number>('frequency');
  const draft = useMemo(
    () =>
      automationDraftSchema.parse({
        allProjects,
        specificMonitors,
        projectIds,
        detectorIds,
        environment,
        frequency,
        name: customName,
        triggers: stripDataConditionGroupId(state.triggers),
        actionFilters: state.actionFilters.map(stripDataConditionGroupId),
      }),
    [
      allProjects,
      specificMonitors,
      projectIds,
      detectorIds,
      environment,
      frequency,
      customName,
      state,
    ]
  );

  const {pathname, search, hash} = useLocation();
  const tooLarge = useMemo(() => {
    const url = new URL(pathname + hash, window.location.origin);
    url.search = serializeAutomationDraftParams(search, {draft});
    return url.href.length > MAX_DRAFT_URL_LENGTH;
  }, [pathname, search, hash, draft]);

  // Clear a stale draft if the latest edits no longer fit.
  const nextDraft = tooLarge ? null : draft;
  const lastDraft = useRef(nextDraft);
  useEffect(() => {
    // Skip the initial render and changes to fields excluded from the URL.
    const previous = lastDraft.current;
    if (
      previous === nextDraft ||
      (previous && nextDraft && parseAsAutomationDraft.eq(previous, nextDraft))
    ) {
      return;
    }
    lastDraft.current = nextDraft;
    setDraft(nextDraft);
  }, [nextDraft, setDraft]);

  return tooLarge ? (
    <Alert variant="warning">
      {t(
        'This draft is too large to save in the URL. Keep this page open until you create the alert.'
      )}
    </Alert>
  ) : null;
}
