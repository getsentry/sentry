import {OrganizationFixture} from 'sentry-fixture/organization';

import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {platformProductAvailability} from 'sentry/components/onboarding/productSelection';
import {registerOverride} from 'sentry/overrideRegistry';
import type {PlatformKey} from 'sentry/types/platform';

import {
  getPlatformInfo,
  toSelectedSdk,
  TRACING_BY_DEFAULT_PLATFORMS,
} from './scmPlatformHelpers';
import {useScmSelectedFeatures} from './useScmSelectedFeatures';

const ERRORS_ONLY = [ProductSolution.ERROR_MONITORING];
const ERRORS_AND_LOGS = [ProductSolution.ERROR_MONITORING, ProductSolution.LOGS];
const ERRORS_AND_TRACING = [
  ProductSolution.ERROR_MONITORING,
  ProductSolution.PERFORMANCE_MONITORING,
];

describe('useScmSelectedFeatures', () => {
  const useExperiment = jest.fn();

  it.each<{
    expected: ProductSolution[];
    exposed: boolean;
    inExperiment: boolean;
    isEligible: boolean;
    name: string;
    platform: PlatformKey | undefined;
    isPending?: boolean;
    pending?: boolean;
    selectedFeatures?: ProductSolution[];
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
      name: 'keeps the selection the user made without reporting exposure',
      platform: 'python-django',
      selectedFeatures: ERRORS_AND_LOGS,
      isEligible: true,
      inExperiment: true,
      expected: ERRORS_AND_LOGS,
      exposed: false,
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
      name: 'is pending while the org is unknown',
      platform: 'python-django',
      isEligible: false,
      isPending: true,
      inExperiment: true,
      expected: ERRORS_ONLY,
      exposed: false,
      pending: true,
    },
    {
      name: 'does not wait for the org when the user made a selection',
      platform: 'python-django',
      selectedFeatures: ERRORS_AND_LOGS,
      isEligible: false,
      isPending: true,
      inExperiment: true,
      expected: ERRORS_AND_LOGS,
      exposed: false,
    },
    {
      name: 'does not wait for the org on platforms without automatic spans',
      platform: 'go',
      isEligible: false,
      isPending: true,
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
  ])(
    '$name',
    ({
      platform,
      selectedFeatures,
      isEligible,
      isPending = false,
      inExperiment,
      expected,
      exposed,
      pending = false,
    }) => {
      registerOverride('react-hook:use-tracing-by-default-eligibility', () => ({
        isEligible,
        isPending,
      }));
      registerOverride('react-hook:use-experiment', useExperiment);
      useExperiment.mockReturnValue({
        inExperiment,
        experimentAssignment: inExperiment ? 'active' : 'control',
      });

      const {result} = renderHookWithProviders(
        () =>
          useScmSelectedFeatures({
            selectedFeatures,
            selectedPlatform: platform && toSelectedSdk(getPlatformInfo(platform)!),
            selectedRepository: undefined,
          }),
        {organization: OrganizationFixture()}
      );

      expect(result.current).toEqual({currentFeatures: expected, isPending: pending});
      expect(useExperiment).toHaveBeenLastCalledWith({
        feature: 'onboarding-tracing-by-default',
        reportExposure: exposed,
      });
    }
  );

  it.each([...TRACING_BY_DEFAULT_PLATFORMS])('%s offers tracing', platform => {
    expect(platformProductAvailability[platform]).toContain(
      ProductSolution.PERFORMANCE_MONITORING
    );
  });
});
