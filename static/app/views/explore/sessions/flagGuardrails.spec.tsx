import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {
  FlagGuardrailBadge,
  worstComparison,
  type FlagGuardrail,
  type GuardrailComparison,
} from 'sentry/components/featureFlags/flagGuardrails';
import {DataConditionGroupLogicType} from 'sentry/types/workflowEngine/dataConditions';
import type {Detector} from 'sentry/types/workflowEngine/detectors';

import {FlagGuardrailsPanel} from './flagGuardrails';

const organization = OrganizationFixture({features: ['sessions-v2']});
const url = `/organizations/${organization.slug}/sessions-v2/flag-guardrails/`;

function comparison(overrides: Partial<GuardrailComparison>): GuardrailComparison {
  return {
    release: 'web-shop@2.5.0',
    cohort: null,
    treatment: {value: 'true', sessions: 100, badShare: 0.02},
    control: {value: 'false', sessions: 200, badShare: 0.02},
    excess: 0,
    zScore: 0,
    pValue: 0.5,
    significant: false,
    rolloutShare: 0.33,
    enoughSessions: true,
    ...overrides,
  };
}

const FIREFOX = comparison({
  cohort: ['browser.name', 'Firefox'],
  treatment: {value: 'true', sessions: 50, badShare: 0.46},
  control: {value: 'false', sessions: 129, badShare: 0.023},
  excess: 0.437,
  zScore: 7.4,
  pValue: 5e-14,
  significant: true,
});

const GUARDRAIL: FlagGuardrail = {
  flag: 'fast_checkout',
  rateName: 'Unhealthy sessions',
  error: null,
  rollback: {
    provider: 'launchdarkly',
    automatic: true,
    hasToken: false,
    lastCalledAt: null,
    lastStatus: null,
    lastError: null,
  },
  comparisons: [
    FIREFOX,
    comparison({cohort: ['browser.name', 'Chrome']}),
    comparison({
      cohort: ['browser.name', 'Opera'],
      treatment: {value: 'true', sessions: 3, badShare: 1},
      enoughSessions: false,
    }),
  ],
  monitor: {
    id: '24',
    name: 'fast_checkout rollout guardrail',
    type: 'flag_rollout_guardrail',
    projectId: '4',
    description: null,
    owner: null,
    createdBy: null,
    dateCreated: '2026-12-22T00:00:00Z',
    dateUpdated: '2026-12-22T00:00:00Z',
    enabled: true,
    workflowIds: [],
    lastTriggered: '2026-12-22T00:00:00Z',
    latestGroup: null,
    config: {},
    conditionGroup: {id: '1', logicType: DataConditionGroupLogicType.ANY, conditions: []},
  } as unknown as Detector,
};

describe('flag guardrails', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('picks the most significant comparison', () => {
    expect(worstComparison([GUARDRAIL])).toBe(FIREFOX);
    expect(
      worstComparison([{...GUARDRAIL, comparisons: [comparison({significant: false})]}])
    ).toBeNull();
  });

  it('shows flag-on against flag-off per cohort and rolls back', async () => {
    const list = MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({flag: 'fast_checkout'})],
      body: [GUARDRAIL],
    });
    const rollback = MockApiClient.addMockResponse({
      url: `${url}24/rollback/`,
      method: 'POST',
      body: {
        ...GUARDRAIL.rollback,
        lastCalledAt: '2026-12-22T15:00:00Z',
        lastStatus: 200,
      },
    });
    render(<FlagGuardrailsPanel flag="fast_checkout" />, {organization});

    expect(
      await screen.findByText('fast_checkout rollout guardrail')
    ).toBeInTheDocument();
    expect(list).toHaveBeenCalled();
    expect(screen.getByText('browser.name=Firefox')).toBeInTheDocument();
    expect(screen.getByText('46%')).toBeInTheDocument();
    expect(screen.getByText('z 7.4')).toBeInTheDocument();
    expect(screen.getByText('p < 0.0001')).toBeInTheDocument();
    // Too few sessions in one arm: counted, not listed.
    expect(screen.queryByText('browser.name=Opera')).not.toBeInTheDocument();
    expect(
      screen.getByText('1 more with too few sessions in one arm to compare.')
    ).toBeInTheDocument();
    expect(
      screen.getByText('Turns the flag off through LaunchDarkly at high priority.')
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Roll back now'}));
    await waitFor(() => expect(rollback).toHaveBeenCalled());
  });

  it('explains when the guardrail window has no overlapping flag arms', async () => {
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({flag: 'fast_checkout'})],
      body: [{...GUARDRAIL, comparisons: []}],
    });
    render(<FlagGuardrailsPanel flag="fast_checkout" />, {organization});

    expect(
      await screen.findByText(
        'No flag-on and flag-off sessions overlap in the guardrail’s window. The rollout may have finished or not started.'
      )
    ).toBeInTheDocument();
    expect(
      screen.queryByText('No release has enough flag-on and flag-off sessions yet.')
    ).not.toBeInTheDocument();
  });

  it('renders nothing without sessions v2', () => {
    const list = MockApiClient.addMockResponse({url, body: [GUARDRAIL]});
    const {container} = render(<FlagGuardrailsPanel flag="fast_checkout" />, {
      organization: OrganizationFixture(),
    });
    expect(container).toBeEmptyDOMElement();
    expect(list).not.toHaveBeenCalled();
  });

  it('badges a suspect flag the guardrail finds worse', async () => {
    MockApiClient.addMockResponse({
      url,
      body: [GUARDRAIL, {...GUARDRAIL, flag: 'other_flag', comparisons: []}],
    });
    render(<FlagGuardrailBadge flag="fast_checkout" />, {organization});
    expect(
      await screen.findByText('Guardrail: +43.7 pts for browser.name=Firefox')
    ).toBeInTheDocument();
  });

  it('does not badge a flag no guardrail finds worse', async () => {
    const list = MockApiClient.addMockResponse({url, body: [GUARDRAIL]});
    const {container} = render(<FlagGuardrailBadge flag="other_flag" />, {organization});
    await waitFor(() => expect(list).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
