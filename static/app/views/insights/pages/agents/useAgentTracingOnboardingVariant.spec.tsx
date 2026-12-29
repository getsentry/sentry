import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import type {Project} from 'sentry/types/project';
import * as analytics from 'sentry/utils/analytics';

import {useAgentTracingOnboardingVariant} from './useAgentTracingOnboardingVariant';

describe('useAgentTracingOnboardingVariant', () => {
  const project = ProjectFixture({id: '1', platform: 'python'});

  it.each([
    {features: [], variant: 'legacy'},
    {features: ['agent-handoff-empty-states-agent-tracing'], variant: 'agent_handoff'},
  ])('shows the $variant onboarding', ({features, variant}) => {
    const trackAnalytics = jest.spyOn(analytics, 'trackAnalytics');
    const organization = OrganizationFixture({features});

    const {result} = renderHookWithProviders(
      () => useAgentTracingOnboardingVariant({page: 'agents', project}),
      {organization}
    );

    expect(result.current).toBe(variant);
    expect(trackAnalytics).toHaveBeenCalledWith('agent-monitoring.onboarding.viewed', {
      organization,
      page: 'agents',
      platform: 'python',
      project_id: '1',
      variant,
    });
  });

  it('records one view per project shown', () => {
    const trackAnalytics = jest.spyOn(analytics, 'trackAnalytics');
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
});
