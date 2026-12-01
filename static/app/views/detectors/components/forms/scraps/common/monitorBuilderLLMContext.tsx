import type {Detector} from 'sentry/types/workflowEngine/detectors';
import type {DetectorBaseValues} from 'sentry/views/detectors/components/forms/detectorForm';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';

const CONTEXT_HINT =
  'Sentry monitor edit page. unsavedValues are the live form values, which may differ from the ' +
  'saved monitor — the user is mid-edit and has not submitted. Answer questions about the ' +
  'configuration from these values, not from a fetched copy of the monitor. Only fields this ' +
  'monitor type actually has are present; a field being absent does not mean it is blank.';

function MonitorBuilderNodeInner({
  detector,
  values,
}: {
  detector: Detector;
  values: DetectorBaseValues;
}) {
  const {description, environment, name, owner, projectId, query, workflowIds} = values;

  useLLMContext({
    priority: 1,
    contextHint: CONTEXT_HINT,
    mode: 'editing',
    id: detector.id,
    type: detector.type,
    unsavedValues: {
      description,
      name,
      owner,
      projectId,
      workflowIds,
      ...(environment === undefined ? {} : {environment}),
      ...(query === undefined ? {} : {query}),
    },
  });

  return null;
}

export const MonitorBuilderNode = registerLLMContext(
  'monitor-builder',
  MonitorBuilderNodeInner
);
