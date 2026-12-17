import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';
import {ProjectFixture} from 'sentry-fixture/project';
import {SeerWorkflowConfigFixture} from 'sentry-fixture/seerWorkflowConfig';

import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {SeerWorkflowConfigResponse} from 'sentry/views/seerWorkflows/types';

import {ScheduledInvestigationForm} from './scheduledInvestigationForm';
import {
  AutomationSnapshotFrame,
  freezeSnapshotTime,
  loadSnapshotProjects,
  makeSnapshotQueryClient,
  SNAPSHOT_TAGS,
  snapshotOrganization,
} from './snapshotTestUtils';

// Under SSR a nested query container never measures itself and reports zero width.
// Let it inherit the width the snapshot frame provides instead.
jest.mock('@sentry/scraps/layout/styles', () => ({
  ...jest.requireActual('@sentry/scraps/layout/styles'),
  ContainerQueryProvider: ({children}: {children: React.ReactNode}) => children,
}));

const READ_SCOPES = [
  'event:read',
  'member:read',
  'org:read',
  'project:read',
  'team:read',
];

// Owners can scope an automation to all projects, which is the default for them
const ownerOrganization = OrganizationFixture({
  features: snapshotOrganization.features,
  access: snapshotOrganization.access,
  orgRole: 'owner',
});

const slackWorkspace = OrganizationIntegrationsFixture({id: '15', name: 'Engineering'});
const slackWorkspacesKey = apiOptions.asInfinite()(
  '/organizations/$organizationIdOrSlug/integrations/',
  {
    path: {organizationIdOrSlug: snapshotOrganization.slug},
    query: {providerKey: 'slack', includeConfig: 0},
    staleTime: 0,
  }
).queryKey;

function makeConfig(params: Partial<SeerWorkflowConfigResponse> = {}) {
  return SeerWorkflowConfigFixture({
    id: '7',
    strategy: 'scheduled_investigation',
    name: 'Checkout investigation',
    projects: [1, 2],
    environments: ['production'],
    serviceAccount: {
      serviceAccountId: '99',
      allProjects: false,
      projectIds: [1, 2, 3],
      scopes: READ_SCOPES,
    },
    ...params,
  });
}

function renderEdit(
  width: number,
  {
    config = makeConfig(),
    readOnly = true,
  }: {config?: SeerWorkflowConfigResponse; readOnly?: boolean} = {}
) {
  const queryClient = config.slackChannel
    ? makeSnapshotQueryClient([
        [
          slackWorkspacesKey,
          {pages: [{json: [slackWorkspace], headers: {}}], pageParams: [undefined]},
        ],
      ])
    : undefined;
  return (
    <AutomationSnapshotFrame width={width} queryClient={queryClient}>
      <ScheduledInvestigationForm
        mode="edit"
        config={config}
        formId="automation-config-7"
        formRef={{current: null}}
        name={config.name ?? ''}
        onSaved={() => {}}
        readOnly={readOnly}
        setFormHasChanges={() => {}}
      />
    </AutomationSnapshotFrame>
  );
}

describe('ScheduledInvestigationForm', () => {
  freezeSnapshotTime();

  loadSnapshotProjects([
    ProjectFixture({id: '1', slug: 'frontend', platform: 'javascript-react'}),
    ProjectFixture({id: '2', slug: 'backend', platform: 'python-django'}),
    ProjectFixture({id: '3', slug: 'checkout-service', platform: 'go'}),
  ]);

  const wide = {viewport: 1024, tags: SNAPSHOT_TAGS};

  // Without all-project access the scope starts on the user's first project
  it.snapshot(
    'create',
    () => (
      <AutomationSnapshotFrame width={1024}>
        <ScheduledInvestigationForm mode="create" kind="agentic_triage" />
      </AutomationSnapshotFrame>
    ),
    wide
  );

  it.snapshot(
    'create-all-projects',
    () => (
      <AutomationSnapshotFrame width={1024} organization={ownerOrganization}>
        <ScheduledInvestigationForm mode="create" kind="agentic_triage" />
      </AutomationSnapshotFrame>
    ),
    wide
  );

  it.snapshot(
    'create-custom',
    () => (
      <AutomationSnapshotFrame width={1024} organization={ownerOrganization}>
        <ScheduledInvestigationForm mode="create" kind="custom" />
      </AutomationSnapshotFrame>
    ),
    wide
  );

  it.snapshot(
    'create-custom-with-issue-events',
    () => (
      <AutomationSnapshotFrame
        width={1024}
        organization={OrganizationFixture({
          features: [...snapshotOrganization.features, 'seer-issue-event-automations'],
          access: snapshotOrganization.access,
        })}
      >
        <ScheduledInvestigationForm mode="create" kind="custom" />
      </AutomationSnapshotFrame>
    ),
    wide
  );

  it.snapshot(
    'edit-issue-events',
    () =>
      renderEdit(1024, {
        readOnly: false,
        config: makeConfig({
          strategy: 'issue_event_investigation',
          actionSettings: {prompt: 'Triage this issue and suggest an owner.'},
          triggers: ['issue.created', 'issue.unresolved'],
          cronSchedules: null,
          environments: [],
        }),
      }),
    wide
  );

  const configWithSlack = makeConfig({
    slackChannel: {
      integrationId: slackWorkspace.id,
      channelId: 'C123',
      channelName: '#deploys',
    },
  });
  it.snapshot('edit-read-only', () => renderEdit(1024, {config: configWithSlack}), wide);

  it.snapshot(
    'edit-configuring',
    () => renderEdit(480, {config: configWithSlack, readOnly: false}),
    {viewport: 480, tags: SNAPSHOT_TAGS}
  );

  it.snapshot(
    'edit-all-projects',
    () => renderEdit(1024, {config: makeConfig({projects: [-1]})}),
    wide
  );
});
