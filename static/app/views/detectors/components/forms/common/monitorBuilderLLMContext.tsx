import {useContext} from 'react';

import {FormContext} from 'sentry/components/forms/formContext';
import {useFormField} from 'sentry/components/workflowEngine/form/useFormField';
import type {Detector} from 'sentry/types/workflowEngine/detectors';
import type {DetectorBaseValues} from 'sentry/views/detectors/components/forms/detectorForm';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';

const CONTEXT_HINT =
  'Sentry monitor edit page. unsavedValues are the live form values, which may differ from the ' +
  'saved monitor — the user is mid-edit and has not submitted. Answer questions about the ' +
  'configuration from these values, not from a fetched copy of the monitor. Only fields this ' +
  'monitor type actually has are present; a field being absent does not mean it is blank.';

type UnsavedValues = Partial<DetectorBaseValues>;

function MonitorBuilderNodeInner({
  detector,
  unsavedValues,
}: {
  detector: Detector;
  unsavedValues: UnsavedValues;
}) {
  useLLMContext({
    // Outranks the page nodes beneath it, so a monitor being edited wins.
    priority: 1,
    contextHint: CONTEXT_HINT,
    mode: 'editing',
    id: detector.id,
    type: detector.type,
    unsavedValues,
  });

  return null;
}

/**
 * Reports the monitor being edited. Renders nothing.
 */
export const MonitorBuilderNode = registerLLMContext(
  'monitor-builder',
  MonitorBuilderNodeInner
);

/**
 * Picks the shared fields from a Scraps detector form's values. Fields the
 * type lacks are left out, not reported as blank.
 */
export function getMonitorBuilderValues({
  description,
  environment,
  name,
  owner,
  projectId,
  query,
  workflowIds,
}: DetectorBaseValues): UnsavedValues {
  return {
    description,
    name,
    owner,
    projectId,
    workflowIds,
    ...(environment === undefined ? {} : {environment}),
    ...(query === undefined ? {} : {query}),
  };
}

/**
 * {@link MonitorBuilderNode} for forms still using the legacy `FormModel`.
 * Must render beneath the form's `FormContext`.
 *
 * Remove once all detector forms have migrated to the new form system.
 */
export function MonitorBuilderNodeDeprecated({detector}: {detector: Detector}) {
  const {form} = useContext(FormContext);

  const candidates = {
    name: useFormField<string>('name'),
    owner: useFormField<string>('owner'),
    projectId: useFormField<string>('projectId'),
    environment: useFormField<string>('environment'),
    description: useFormField<string>('description'),
    query: useFormField<string>('query'),
    workflowIds: useFormField<string[]>('workflowIds'),
  };

  // `FormModel.getValue` returns '' for a field the form does not define — see
  // the XXX in components/forms/model.tsx — so an unfiltered list would report
  // an empty `query` on a cron edit, which has no query at all.
  const unsavedValues = Object.fromEntries(
    Object.entries(candidates).filter(([field]) => form?.fields.has(field))
  );

  return <MonitorBuilderNode detector={detector} unsavedValues={unsavedValues} />;
}
