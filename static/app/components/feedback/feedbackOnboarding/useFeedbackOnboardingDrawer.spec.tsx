import {
  renderHookWithProviders,
  screen,
  waitForDrawerToHide,
} from 'sentry-test/reactTestingLibrary';

import {
  OnboardingDrawerKey,
  OnboardingDrawerStore,
} from 'sentry/stores/onboardingDrawerStore';

import {useFeedbackOnboardingDrawer} from './useFeedbackOnboardingDrawer';

jest.mock('./sidebar', () => ({FeedbackOnboardingSidebar: () => null}));

afterEach(() => {
  window.history.replaceState(null, '', '/');
  OnboardingDrawerStore.close();
});

it('keeps feedback setup open for query changes and closes it on a different path', async () => {
  const name = 'Getting Started with Feedback';
  window.history.replaceState(null, '', '/issues/feedback/');
  OnboardingDrawerStore.open(OnboardingDrawerKey.FEEDBACK_ONBOARDING);
  const {router} = renderHookWithProviders(useFeedbackOnboardingDrawer, {
    initialRouterConfig: {location: {pathname: '/issues/feedback/'}},
  });
  const drawer = await screen.findByRole('complementary', {name});

  router.navigate('?mode=jsLoader');
  expect(drawer).toBeInTheDocument();

  // Browser history updates before the router reports the new location.
  window.history.replaceState(null, '', '/issues/');
  router.navigate('/issues/');
  await waitForDrawerToHide(name);
});
