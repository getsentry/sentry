import type {SeerWorkflowConfigResponse} from 'sentry/views/seerWorkflows/types';

export function SeerWorkflowConfigFixture(
  params: Partial<SeerWorkflowConfigResponse> = {}
): SeerWorkflowConfigResponse {
  return {
    id: '1',
    strategy: 'agentic_triage',
    enabled: true,
    cronSchedules: [{crontab: '0 10,22 * * *', timezone: 'UTC'}],
    nextFireAt: '2026-04-20T22:00:00Z',
    version: 1,
    projects: [],
    projectIds: [],
    monitorIds: [],
    environments: [],
    filters: {},
    outputPolicy: {},
    actionSettings: {},
    seededDefault: null,
    serviceAccount: null,
    slackChannel: null,
    triggers: null,
    issueFilters: null,
    dateAdded: '2026-10-01T00:00:00Z',
    dateUpdated: '2026-10-01T00:00:00Z',
    ...params,
  };
}
