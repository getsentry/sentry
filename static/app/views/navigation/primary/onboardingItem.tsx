import {Fragment, lazy, Suspense, useEffect} from 'react';
import {css, useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {IconCheckmark} from '@sentry/icons/checkmark';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {useOnboardingSidebar} from 'sentry/components/onboarding/useOnboardingSidebar';
import {useOnboardingTasks} from 'sentry/components/onboardingWizard/useOnboardingTasks';
import {ProgressRing} from 'sentry/components/progressRing';
import {t} from 'sentry/locale';
import {
  OnboardingDrawerKey,
  OnboardingDrawerStore,
  useIsOnboardingDrawerOpen,
} from 'sentry/stores/onboardingDrawerStore';
import type {OnboardingTask} from 'sentry/types/onboarding';
import {trackAnalytics} from 'sentry/utils/analytics';
import {isDemoModeActive} from 'sentry/utils/demoMode';
import {useLocalStorageState} from 'sentry/utils/useLocalStorageState';
import {useOrganization} from 'sentry/utils/useOrganization';
import {usePrimaryNavigation} from 'sentry/views/navigation/primaryNavigationContext';

import {PrimaryNavigation, usePrimaryNavigationButtonOverlay} from './components';

const OnboardingSidebarContent = lazy(() =>
  import('sentry/components/onboardingWizard/content').then(m => ({
    default: m.OnboardingSidebarContent,
  }))
);

function OnboardingItem({
  allTasks,
  doneTasks,
  completeTasks,
  isActive,
  refetch,
}: {
  allTasks: OnboardingTask[];
  completeTasks: OnboardingTask[];
  doneTasks: OnboardingTask[];
  isActive: boolean;
  refetch: () => void;
}) {
  const theme = useTheme();
  const {layout} = usePrimaryNavigation();
  const isMobile = layout === 'mobile';
  const demoMode = isDemoModeActive();
  const label = demoMode ? t('Guided Tours') : t('Onboarding');
  const pendingCompletionSeen = doneTasks.length !== completeTasks.length;
  const {activateSidebar} = useOnboardingSidebar();

  const {
    isOpen,
    triggerProps: overlayTriggerProps,
    overlayProps,
  } = usePrimaryNavigationButtonOverlay({
    isOpen: isActive,
    onOpenChange: newIsOpen => {
      if (newIsOpen) {
        activateSidebar({
          recordAnalytics: !demoMode && !isActive,
          userClicked: true,
          source: 'onboarding_sidebar',
        });
      } else {
        OnboardingDrawerStore.close();
      }
    },
  });

  return (
    <Fragment>
      <PrimaryNavigation.Button
        analyticsKey="onboarding"
        buttonProps={{
          ...overlayTriggerProps,
          onMouseEnter: refetch,
          icon: (
            <ProgressRingWrapper isMobile={isMobile}>
              <OnboardingProgressRing
                isMobile={isMobile}
                animate
                textCss={() => css`
                  font-size: ${theme.font.size.sm};
                  font-weight: ${theme.font.weight.sans.medium};
                  color: ${theme.tokens.content.accent};
                  ${isMobile && 'display: none'};
                `}
                text={
                  doneTasks.length === allTasks.length ? (
                    <IconCheckmark size="xs" />
                  ) : (
                    doneTasks.length
                  )
                }
                value={(doneTasks.length / allTasks.length) * 100}
                backgroundColor={theme.colors.gray200}
                progressEndcaps="round"
                progressColor={theme.tokens.content.accent}
                size={isMobile ? 14 : 18}
                barWidth={isMobile ? 2 : 2}
              />
            </ProgressRingWrapper>
          ),
        }}
        label={label}
        indicator={pendingCompletionSeen ? 'accent' : undefined}
      />
      {isOpen && (
        <PrimaryNavigation.ButtonOverlay overlayProps={overlayProps}>
          <ErrorBoundary mini>
            <Suspense fallback={<LoadingIndicator />}>
              <OnboardingSidebarContent onClose={OnboardingDrawerStore.close} />
            </Suspense>
          </ErrorBoundary>
        </PrimaryNavigation.ButtonOverlay>
      )}
    </Fragment>
  );
}

export function PrimaryNavigationOnboardingItem() {
  const isActive = useIsOnboardingDrawerOpen(OnboardingDrawerKey.ONBOARDING_WIZARD);
  const organization = useOrganization();
  const [quickStartCompleted, setQuickStartCompleted] = useLocalStorageState(
    `quick-start:${organization.slug}:completed`,
    false
  );

  const demoMode = isDemoModeActive();

  const {allTasks, doneTasks, completeTasks, refetch} = useOnboardingTasks({
    disabled: !isActive,
  });

  const allTasksCompleted = allTasks.length === completeTasks.length;

  const skipQuickStart =
    (!demoMode && !organization.features?.includes('onboarding')) ||
    (allTasksCompleted && !isActive);

  useEffect(() => {
    if (!allTasksCompleted || skipQuickStart || quickStartCompleted) {
      return;
    }

    if (demoMode) {
      return;
    }

    trackAnalytics('quick_start.completed', {
      organization,
      referrer: 'onboarding_sidebar',
    });

    setQuickStartCompleted(true);
  }, [
    demoMode,
    organization,
    skipQuickStart,
    quickStartCompleted,
    setQuickStartCompleted,
    allTasksCompleted,
  ]);

  if (skipQuickStart) {
    return null;
  }

  return (
    <OnboardingItem
      allTasks={allTasks}
      doneTasks={doneTasks}
      completeTasks={completeTasks}
      isActive={isActive}
      refetch={refetch}
    />
  );
}

// This wrapper matches the size of other nav button icons. This is ncessary
// because the progress ring is larger than the icons, but we want this
// to be sized similarly to other nav buttons.
const ProgressRingWrapper = styled('div')<{isMobile: boolean}>`
  height: ${p => (p.isMobile ? '14px' : '12px')};
  width: ${p => (p.isMobile ? '14px' : '12px')};
  position: relative;
`;

const OnboardingProgressRing = styled(ProgressRing)<{isMobile: boolean}>`
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
`;
