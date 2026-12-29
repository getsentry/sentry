import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import type {DisabledProducts} from 'sentry/components/onboarding/productSelection';

import {ScmFeatureSelectionCards} from './scmFeatureSelectionCards';
import {FALLBACK_FEATURE_META} from './useScmFeatureMeta';

const NO_DISABLED: DisabledProducts = {};

const ALL_FEATURES = [
  ProductSolution.ERROR_MONITORING,
  ProductSolution.PERFORMANCE_MONITORING,
  ProductSolution.SESSION_REPLAY,
  ProductSolution.PROFILING,
  ProductSolution.LOGS,
  ProductSolution.METRICS,
];

describe('ScmFeatureSelectionCards', () => {
  it('renders all available features', () => {
    render(
      <ScmFeatureSelectionCards
        availableFeatures={ALL_FEATURES}
        selectedFeatures={[ProductSolution.ERROR_MONITORING]}
        disabledProducts={NO_DISABLED}
        onToggleFeature={jest.fn()}
        featureMeta={FALLBACK_FEATURE_META}
        isOnboarding
      />
    );

    expect(screen.getByText('Error monitoring')).toBeInTheDocument();
    expect(screen.getByText('Tracing')).toBeInTheDocument();
    expect(screen.getByText('Session replay')).toBeInTheDocument();
    expect(screen.getByText('Profiling')).toBeInTheDocument();
    expect(screen.getByText('Logging')).toBeInTheDocument();
    expect(screen.getByText('Application Metrics')).toBeInTheDocument();
  });

  it('renders only passed features', () => {
    render(
      <ScmFeatureSelectionCards
        availableFeatures={[
          ProductSolution.ERROR_MONITORING,
          ProductSolution.PERFORMANCE_MONITORING,
        ]}
        selectedFeatures={[ProductSolution.ERROR_MONITORING]}
        disabledProducts={NO_DISABLED}
        onToggleFeature={jest.fn()}
        featureMeta={FALLBACK_FEATURE_META}
        isOnboarding
      />
    );

    expect(screen.getAllByRole('checkbox')).toHaveLength(2);
  });

  it('shows no selectable cards while the selection loads', () => {
    render(
      <ScmFeatureSelectionCards
        availableFeatures={ALL_FEATURES}
        selectedFeatures={[ProductSolution.ERROR_MONITORING]}
        disabledProducts={NO_DISABLED}
        onToggleFeature={jest.fn()}
        featureMeta={FALLBACK_FEATURE_META}
        isOnboarding
        isSelectionLoading
      />
    );

    expect(screen.getByRole('group')).toHaveAttribute('aria-busy', 'true');
    expect(screen.getAllByTestId('loading-placeholder')).toHaveLength(
      ALL_FEATURES.length
    );
    for (const checkbox of screen.getAllByRole('checkbox')) {
      expect(checkbox).not.toBeVisible();
    }
  });

  it('error monitoring card is always disabled', async () => {
    const onToggleFeature = jest.fn();

    render(
      <ScmFeatureSelectionCards
        availableFeatures={ALL_FEATURES}
        selectedFeatures={[ProductSolution.ERROR_MONITORING]}
        disabledProducts={NO_DISABLED}
        onToggleFeature={onToggleFeature}
        featureMeta={FALLBACK_FEATURE_META}
        isOnboarding
      />
    );

    const errorMonitoringCard = screen.getByRole('checkbox', {name: /Error monitoring/});
    expect(errorMonitoringCard).toHaveAttribute('aria-disabled', 'true');

    await userEvent.tab();
    expect(errorMonitoringCard).toHaveFocus();
    expect(
      await screen.findByText('Error monitoring is always enabled')
    ).toBeInTheDocument();

    await userEvent.click(errorMonitoringCard);
    expect(onToggleFeature).not.toHaveBeenCalled();
  });

  it('clicking a non-disabled feature calls onToggleFeature', async () => {
    const onToggleFeature = jest.fn();

    render(
      <ScmFeatureSelectionCards
        availableFeatures={[
          ProductSolution.ERROR_MONITORING,
          ProductSolution.PERFORMANCE_MONITORING,
        ]}
        selectedFeatures={[ProductSolution.ERROR_MONITORING]}
        disabledProducts={NO_DISABLED}
        onToggleFeature={onToggleFeature}
        featureMeta={FALLBACK_FEATURE_META}
        isOnboarding
      />
    );

    await userEvent.click(screen.getByRole('checkbox', {name: /Tracing/}));
    expect(onToggleFeature).toHaveBeenCalledWith(ProductSolution.PERFORMANCE_MONITORING);
  });

  it('plan-disabled features render as disabled', () => {
    render(
      <ScmFeatureSelectionCards
        availableFeatures={ALL_FEATURES}
        selectedFeatures={[ProductSolution.ERROR_MONITORING]}
        disabledProducts={{
          [ProductSolution.SESSION_REPLAY]: {reason: 'Not available on your plan'},
          [ProductSolution.PROFILING]: {reason: 'Not available on your plan'},
        }}
        onToggleFeature={jest.fn()}
        featureMeta={FALLBACK_FEATURE_META}
        isOnboarding
      />
    );

    expect(screen.getByRole('checkbox', {name: /Session replay/})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(screen.getByRole('checkbox', {name: /Profiling/})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(screen.getByRole('checkbox', {name: /Tracing/})).not.toHaveAttribute(
      'aria-disabled'
    );
  });

  it('error monitoring checkbox is always checked', () => {
    render(
      <ScmFeatureSelectionCards
        availableFeatures={ALL_FEATURES}
        selectedFeatures={[]}
        disabledProducts={NO_DISABLED}
        onToggleFeature={jest.fn()}
        featureMeta={FALLBACK_FEATURE_META}
        isOnboarding
      />
    );

    const errorMonitoringCard = screen.getByRole('checkbox', {name: /Error monitoring/});
    expect(errorMonitoringCard).toBeChecked();
  });

  it('renders volume strings from featureMeta', () => {
    render(
      <ScmFeatureSelectionCards
        availableFeatures={ALL_FEATURES}
        selectedFeatures={[ProductSolution.ERROR_MONITORING]}
        disabledProducts={NO_DISABLED}
        onToggleFeature={jest.fn()}
        featureMeta={FALLBACK_FEATURE_META}
        isOnboarding
      />
    );

    expect(screen.getByText('5,000 errors / mo')).toBeInTheDocument();
    expect(screen.getByText('5M spans / mo')).toBeInTheDocument();
    expect(screen.getByText('Usage-based')).toBeInTheDocument();
  });

  it('describes a card with its volume tooltip without adding it to the name', () => {
    render(
      <ScmFeatureSelectionCards
        availableFeatures={ALL_FEATURES}
        selectedFeatures={[ProductSolution.ERROR_MONITORING]}
        disabledProducts={NO_DISABLED}
        onToggleFeature={jest.fn()}
        featureMeta={FALLBACK_FEATURE_META}
        isOnboarding
      />
    );

    const tracingCard = screen.getByRole('checkbox', {name: /Tracing/});
    expect(tracingCard).toHaveAccessibleDescription(
      'Your Free plan includes 5M spans / month. Upgrade to Team or Business to send more.'
    );
    expect(tracingCard).not.toHaveAccessibleName(/Free plan includes/);

    // The volume label sits inside the card button, so it must not be a focus
    // stop of its own: interactive content cannot nest inside a button.
    expect(tracingCard.querySelector('[tabindex="0"]')).toBeNull();
  });

  it('renders skeletons in place of volume tags while loading', () => {
    render(
      <ScmFeatureSelectionCards
        availableFeatures={ALL_FEATURES}
        selectedFeatures={[ProductSolution.ERROR_MONITORING]}
        disabledProducts={NO_DISABLED}
        onToggleFeature={jest.fn()}
        featureMeta={FALLBACK_FEATURE_META}
        isOnboarding
        isVolumeLoading
      />
    );

    expect(screen.queryByText('5,000 errors / mo')).not.toBeInTheDocument();
    expect(screen.getAllByTestId('loading-placeholder')).toHaveLength(
      ALL_FEATURES.length
    );
  });
});
