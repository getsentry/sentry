import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';

import {useAgentTracingOnboardingVariant} from './useAgentTracingOnboardingVariant';

jest.mock('sentry/utils/analytics');

describe('useAgentTracingOnboardingVariant', () => {
  const project = ProjectFixture({id: '1', platform: 'python'});

  beforeEach(() => {
    jest.mocked(trackAnalytics).mockClear();
  });

  it('shows the legacy onboarding without the flag', () => {
    const organization = OrganizationFixture();

    const {result} = renderHookWithProviders(
      () => useAgentTracingOnboardingVariant({page: 'agents', project}),
      {organization}
    );

    expect(result.current).toBe('legacy');
    expect(trackAnalytics).toHaveBeenCalledWith('agent-monitoring.onboarding.viewed', {
      organization,
      page: 'agents',
      platform: 'python',
      project_id: '1',
      variant: 'legacy',
    });
  });

  it('shows the agent handoff empty state with the flag', () => {
    const organization = OrganizationFixture({
      features: ['agent-handoff-empty-states-agent-tracing'],
    });

    const {result} = renderHookWithProviders(
      () => useAgentTracingOnboardingVariant({page: 'conversations', project}),
      {organization}
    );

    expect(result.current).toBe('agent_handoff');
    expect(trackAnalytics).toHaveBeenCalledWith(
      'agent-monitoring.onboarding.viewed',
      expect.objectContaining({page: 'conversations', variant: 'agent_handoff'})
    );
  });

  it('records one view per project shown', () => {
    const organization = OrganizationFixture();
    const otherProject = ProjectFixture({id: '2', platform: 'node'});

    const {rerender} = renderHookWithProviders(
      (props: {project: Project | undefined}) =>
        useAgentTracingOnboardingVariant({page: 'agents', project: props.project}),
      {organization, initialProps: {project}}
    );
    rerender({project: {...project}});
    rerender({project: otherProject});

    expect(trackAnalytics).toHaveBeenCalledTimes(2);
    expect(trackAnalytics).toHaveBeenLastCalledWith(
      'agent-monitoring.onboarding.viewed',
      expect.objectContaining({project_id: '2'})
    );
  });

  it('records nothing without a project', () => {
    renderHookWithProviders(
      () => useAgentTracingOnboardingVariant({page: 'agents', project: undefined}),
      {organization: OrganizationFixture()}
    );

    expect(trackAnalytics).not.toHaveBeenCalled();
  });
});
