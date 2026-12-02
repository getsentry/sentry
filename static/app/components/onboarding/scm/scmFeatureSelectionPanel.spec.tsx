import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, waitForElementToBeRemoved} from 'sentry-test/reactTestingLibrary';

import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {registerOverride} from 'sentry/overrideRegistry';
import type {OnboardingSelectedSDK} from 'sentry/types/onboarding';

import {ScmFeatureSelectionPanel} from './scmFeatureSelectionPanel';
import {FALLBACK_FEATURE_META, type UseScmFeatureMetaResult} from './useScmFeatureMeta';

const pythonPlatform: OnboardingSelectedSDK = {
  key: 'python',
  name: 'Python',
  language: 'python',
  type: 'language',
  link: 'https://docs.sentry.io/platforms/python/',
  category: 'popular',
};

// Wizard-driven: in PLATFORM_PRODUCT_INFO but not platformProductAvailability,
// so the panel renders the read-only cards.
const nextjsPlatform: OnboardingSelectedSDK = {
  key: 'javascript-nextjs',
  name: 'Next.js',
  language: 'javascript',
  type: 'framework',
  link: 'https://docs.sentry.io/platforms/javascript/guides/nextjs/',
  category: 'browser',
};

// In neither platformProductAvailability nor PLATFORM_PRODUCT_INFO, so the
// section has nothing to configure.
const platformWithoutProducts: OnboardingSelectedSDK = {
  key: 'other',
  name: 'Other',
  language: 'other',
  type: 'language',
  link: 'https://docs.sentry.io/platforms/',
  category: 'popular',
};

function defaultProps(overrides: Partial<Record<string, unknown>> = {}) {
  return {
    analyticsFlow: 'onboarding' as const,
    selectedRepository: undefined,
    selectedPlatform: pythonPlatform,
    selectedFeatures: [ProductSolution.ERROR_MONITORING],
    onFeaturesChange: jest.fn(),
    ...overrides,
  };
}

function featureMetaWithTrial(hasActiveTrial: boolean): UseScmFeatureMetaResult {
  return {meta: FALLBACK_FEATURE_META, isLoading: false, hasActiveTrial};
}

describe('ScmFeatureSelectionPanel', () => {
  const organization = OrganizationFixture({
    features: ['session-replay', 'profiling-view'],
  });

  beforeEach(() => {
    registerOverride('react-hook:use-scm-feature-meta', () =>
      featureMetaWithTrial(false)
    );
  });

  it('shows the trial banner and per-feature volumes to an org on a trial', async () => {
    registerOverride('react-hook:use-scm-feature-meta', () => featureMetaWithTrial(true));

    render(
      <ScmFeatureSelectionPanel {...defaultProps({analyticsFlow: 'onboarding'})} />,
      {organization}
    );

    expect(await screen.findByText('What do you want to track?')).toBeInTheDocument();
    expect(screen.getByText(/unlimited volume for 14 days/)).toBeInTheDocument();
    expect(screen.getAllByText('After 14 days')).not.toHaveLength(0);
    expect(screen.getByText('5,000 errors / mo')).toBeInTheDocument();
  });

  it('shows free plan volumes without a trial promise to an org with no trial', async () => {
    render(
      <ScmFeatureSelectionPanel {...defaultProps({analyticsFlow: 'onboarding'})} />,
      {organization}
    );

    expect(await screen.findByText('What do you want to track?')).toBeInTheDocument();
    expect(screen.queryByText(/14 days/)).not.toBeInTheDocument();
    expect(screen.getAllByText('Free plan')).not.toHaveLength(0);
    expect(screen.getByText('5,000 errors / mo')).toBeInTheDocument();
  });

  it('hides the trial banner and per-feature volumes outside onboarding', async () => {
    render(
      <ScmFeatureSelectionPanel {...defaultProps({analyticsFlow: 'project-creation'})} />,
      {organization}
    );

    // Feature cards still render under a Products header, without the
    // trial/billing framing.
    expect(await screen.findByText('Products')).toBeInTheDocument();
    expect(screen.getByRole('checkbox', {name: /Tracing/})).toBeInTheDocument();

    expect(screen.queryByText(/unlimited volume for 14 days/)).not.toBeInTheDocument();
    expect(screen.queryByText('5,000 errors / mo')).not.toBeInTheDocument();
  });

  it('shows per-product volumes on the read-only cards during onboarding', async () => {
    render(
      <ScmFeatureSelectionPanel
        {...defaultProps({analyticsFlow: 'onboarding', selectedPlatform: nextjsPlatform})}
      />,
      {organization}
    );

    expect(
      await screen.findByText(
        'Your setup wizard will ask which of these to turn on in the next step.'
      )
    ).toBeInTheDocument();
    expect(screen.getByText('5,000 errors / mo')).toBeInTheDocument();
  });

  it('hides per-product volumes on the read-only cards outside onboarding', async () => {
    render(
      <ScmFeatureSelectionPanel
        {...defaultProps({
          analyticsFlow: 'project-creation',
          selectedPlatform: nextjsPlatform,
        })}
      />,
      {organization}
    );

    expect(await screen.findByText('Error monitoring')).toBeInTheDocument();
    expect(screen.queryByText('5,000 errors / mo')).not.toBeInTheDocument();
  });

  it('reveals the cards once a platform with products is chosen', async () => {
    const {rerender} = render(
      <ScmFeatureSelectionPanel
        {...defaultProps({
          analyticsFlow: 'project-creation',
          selectedPlatform: undefined,
        })}
      />,
      {organization}
    );

    expect(await screen.findByText('Products')).toBeInTheDocument();
    expect(
      screen.getByText('Select a platform to configure products')
    ).toBeInTheDocument();
    expect(screen.queryByRole('checkbox', {name: /Tracing/})).not.toBeInTheDocument();

    rerender(
      <ScmFeatureSelectionPanel
        {...defaultProps({
          analyticsFlow: 'project-creation',
          selectedPlatform: pythonPlatform,
        })}
      />
    );

    expect(await screen.findByRole('checkbox', {name: /Tracing/})).toBeInTheDocument();
    expect(
      screen.queryByText('Select a platform to configure products')
    ).not.toBeInTheDocument();
  });

  it('drops the section and its trailing divider for a platform with no products', async () => {
    const {rerender} = render(
      <ScmFeatureSelectionPanel
        {...defaultProps({
          analyticsFlow: 'project-creation',
          selectedPlatform: pythonPlatform,
          trailing: <div>Trailing divider</div>,
        })}
      />,
      {organization}
    );

    expect(await screen.findByText('Products')).toBeInTheDocument();
    expect(screen.getByText('Trailing divider')).toBeInTheDocument();

    rerender(
      <ScmFeatureSelectionPanel
        {...defaultProps({
          analyticsFlow: 'project-creation',
          selectedPlatform: platformWithoutProducts,
          trailing: <div>Trailing divider</div>,
        })}
      />
    );

    await waitForElementToBeRemoved(() => screen.queryByText('Products'));
    expect(screen.queryByText('Trailing divider')).not.toBeInTheDocument();
  });
});
