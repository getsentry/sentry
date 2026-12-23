import {OrganizationFixture} from 'sentry-fixture/organization';

import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {platformProductAvailability} from 'sentry/components/onboarding/productSelection';
import {registerOverride} from 'sentry/overrideRegistry';
import type {PlatformKey} from 'sentry/types/platform';

import {TRACING_BY_DEFAULT_PLATFORMS} from './scmPlatformHelpers';
import {useScmDefaultFeatures} from './useScmDefaultFeatures';

const ERRORS_ONLY = [ProductSolution.ERROR_MONITORING];
const ERRORS_AND_TRACING = [
  ProductSolution.ERROR_MONITORING,
  ProductSolution.PERFORMANCE_MONITORING,
];

describe('useScmDefaultFeatures', () => {
  const useExperiment = jest.fn();

  function setup({
    isEligible,
    inExperiment,
  }: {
    inExperiment: boolean;
    isEligible: boolean;
  }) {
    registerOverride('react-hook:use-tracing-by-default-eligibility', () => isEligible);
    useExperiment.mockReturnValue({
      inExperiment,
      experimentAssignment: inExperiment ? 'active' : 'control',
    });
    registerOverride('react-hook:use-experiment', useExperiment);
  }

  it.each<{
    expected: ProductSolution[];
    exposed: boolean;
    inExperiment: boolean;
    isEligible: boolean;
    name: string;
    platform: PlatformKey | undefined;
  }>([
    {
      name: 'adds tracing in the active group',
      platform: 'python-django',
      isEligible: true,
      inExperiment: true,
      expected: ERRORS_AND_TRACING,
      exposed: true,
    },
    {
      name: 'keeps errors only in the control group and reports exposure',
      platform: 'python-django',
      isEligible: true,
      inExperiment: false,
      expected: ERRORS_ONLY,
      exposed: true,
    },
    {
      name: 'leaves out orgs that are not eligible',
      platform: 'python-django',
      isEligible: false,
      inExperiment: true,
      expected: ERRORS_ONLY,
      exposed: false,
    },
    {
      name: 'leaves out platforms without automatic spans',
      platform: 'go',
      isEligible: true,
      inExperiment: true,
      expected: ERRORS_ONLY,
      exposed: false,
    },
    {
      name: 'waits for a platform',
      platform: undefined,
      isEligible: true,
      inExperiment: true,
      expected: ERRORS_ONLY,
      exposed: false,
    },
  ])('$name', ({platform, isEligible, inExperiment, expected, exposed}) => {
    setup({isEligible, inExperiment});

    const {result} = renderHookWithProviders(() => useScmDefaultFeatures(platform), {
      organization: OrganizationFixture(),
    });

    expect(result.current).toEqual(expected);
    expect(useExperiment).toHaveBeenLastCalledWith({
      feature: 'onboarding-tracing-by-default',
      reportExposure: exposed,
    });
  });

  it.each([...TRACING_BY_DEFAULT_PLATFORMS])('%s offers tracing', platform => {
    expect(platformProductAvailability[platform]).toContain(
      ProductSolution.PERFORMANCE_MONITORING
    );
  });
});
