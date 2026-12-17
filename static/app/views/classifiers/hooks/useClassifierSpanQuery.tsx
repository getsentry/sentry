import type {TelemetryClassifier} from 'sentry/views/classifiers/types';
import {classifierHasAgentFilter} from 'sentry/views/classifiers/utils';
import {useAgentFilter} from 'sentry/views/insights/pages/agents/hooks/useAgentFilter';

/**
 * Results don't store the agent that produced them, so the agent filter keeps results
 * whose trace has a span from one of the selected agents.
 */
export function useClassifierSpanQuery(classifier: TelemetryClassifier) {
  const {agentQuery} = useAgentFilter();
  return agentQuery && classifierHasAgentFilter(classifier.filterQuery)
    ? [agentQuery]
    : undefined;
}
