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
