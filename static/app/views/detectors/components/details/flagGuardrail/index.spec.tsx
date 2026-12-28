import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import type {FlagGuardrail} from 'sentry/components/featureFlags/flagGuardrails';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {DataConditionGroupLogicType} from 'sentry/types/workflowEngine/dataConditions';
import type {FlagGuardrailDetector} from 'sentry/types/workflowEngine/detectors';

import {FlagGuardrailDetectorDetails} from './index';

const organization = OrganizationFixture({
  features: ['sessions-v2'],
  access: ['org:write', 'alerts:write'],
});
const project = ProjectFixture({access: ['alerts:write', 'project:write']});
const guardrailsUrl = `/organizations/${organization.slug}/sessions-v2/flag-guardrails/`;
const rollbackUrl = `${guardrailsUrl}24/rollback/`;

const DETECTOR: FlagGuardrailDetector = {
  id: '24',
  name: 'fast_checkout rollout guardrail',
  type: 'flag_rollout_guardrail',
  projectId: project.id,
  description: null,
  owner: null,
  createdBy: null,
  dateCreated: '2026-12-22T00:00:00Z',
  dateUpdated: '2026-12-22T00:00:00Z',
  enabled: true,
  workflowIds: [],
  lastTriggered: '2026-12-22T00:00:00Z',
  latestGroup: null,
  config: {flag: 'fast_checkout', metric: 'healthy_rate', cohorts: ['browser.name']},
  conditionGroup: {id: '1', logicType: DataConditionGroupLogicType.ANY, conditions: []},
} as unknown as FlagGuardrailDetector;

function guardrail(rollback: FlagGuardrail['rollback']): FlagGuardrail {
  return {
    flag: 'fast_checkout',
    rateName: 'Unhealthy sessions',
    error: null,
    rollback,
    monitor: DETECTOR,
    comparisons: [
      {
        release: 'web-shop@2.5.0',
        cohort: ['browser.name', 'Firefox'],
        treatment: {value: 'true', sessions: 50, badShare: 0.46},
        control: {value: 'false', sessions: 129, badShare: 0.023},
        excess: 0.437,
        zScore: 7.4,
        pValue: 5e-14,
        significant: true,
        rolloutShare: 0.28,
        enoughSessions: true,
      },
    ],
  };
}

describe('FlagGuardrailDetectorDetails', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    ProjectsStore.loadInitialData([project]);
    MockApiClient.addMockResponse({url: '/organizations/org-slug/members/', body: []});
    MockApiClient.addMockResponse({url: '/organizations/org-slug/users/', body: []});
    MockApiClient.addMockResponse({url: '/organizations/org-slug/workflows/', body: []});
    MockApiClient.addMockResponse({url: '/organizations/org-slug/detectors/', body: []});
    MockApiClient.addMockResponse({url: '/organizations/org-slug/issues/', body: []});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/open-periods/',
      body: [],
    });
  });

  it('shows the comparison and rolls back through the stored target', async () => {
    MockApiClient.addMockResponse({
      url: guardrailsUrl,
      body: [
        guardrail({
          provider: 'statsig',
          automatic: false,
          hasToken: true,
          lastCalledAt: null,
          lastStatus: null,
          lastError: null,
        }),
      ],
    });
    const rollBack = MockApiClient.addMockResponse({
      url: rollbackUrl,
      method: 'POST',
      body: {},
    });

    render(<FlagGuardrailDetectorDetails detector={DETECTOR} />, {organization});

    expect(await screen.findByText('browser.name=Firefox')).toBeInTheDocument();
    expect(screen.getByText('z 7.4')).toBeInTheDocument();
    expect(
      screen.getByText('Rolls back through Statsig when you ask.')
    ).toBeInTheDocument();
    // The stored token is never shown, only that one is set.
    expect(
      screen.getByText('A token is set. Enter a new one to replace it.')
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Token')).toHaveValue('');

    await userEvent.click(screen.getByRole('button', {name: 'Roll back now'}));
    await waitFor(() => expect(rollBack).toHaveBeenCalled());
  });

  it('replaces the token and keeps the stored URL', async () => {
    MockApiClient.addMockResponse({
      url: guardrailsUrl,
      body: [
        guardrail({
          provider: 'unleash',
          automatic: true,
          hasToken: true,
          lastCalledAt: null,
          lastStatus: null,
          lastError: null,
        }),
      ],
    });
    const save = MockApiClient.addMockResponse({
      url: rollbackUrl,
      method: 'PUT',
      body: {},
    });

    render(<FlagGuardrailDetectorDetails detector={DETECTOR} />, {organization});

    await userEvent.type(await screen.findByLabelText('Token'), 'new-token');
    await userEvent.click(screen.getByRole('button', {name: 'Save rollback target'}));

    await waitFor(() =>
      expect(save).toHaveBeenCalledWith(
        rollbackUrl,
        expect.objectContaining({
          method: 'PUT',
          data: {provider: 'unleash', automatic: true, token: 'new-token'},
        })
      )
    );
  });

  it('sets a first rollback target', async () => {
    MockApiClient.addMockResponse({url: guardrailsUrl, body: [guardrail(null)]});
    const save = MockApiClient.addMockResponse({
      url: rollbackUrl,
      method: 'PUT',
      body: {},
    });

    render(<FlagGuardrailDetectorDetails detector={DETECTOR} />, {organization});

    expect(await screen.findByText('No rollback target yet.')).toBeInTheDocument();
    // A first target needs its URL.
    await userEvent.click(screen.getByRole('button', {name: 'Save rollback target'}));
    expect(save).not.toHaveBeenCalled();

    await userEvent.type(
      screen.getByLabelText('URL'),
      'https://app.launchdarkly.com/webhook/triggers/x'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Save rollback target'}));

    await waitFor(() =>
      expect(save).toHaveBeenCalledWith(
        rollbackUrl,
        expect.objectContaining({
          data: {
            provider: 'launchdarkly',
            automatic: true,
            url: 'https://app.launchdarkly.com/webhook/triggers/x',
          },
        })
      )
    );
  });
});
