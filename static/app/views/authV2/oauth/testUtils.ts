import {act, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

/**
 * Hovers the approval button and fakes timers only while its one-second click-through
 * countdown runs, so tests don't wait for it in real time.
 */
export async function waitForAuthorization(name = 'Authorize') {
  const button = await screen.findByRole('button', {name});
  // Keep the fixed date from `resetMockDate`.
  jest.useFakeTimers({doNotFake: ['Date']});
  try {
    await userEvent.setup({advanceTimers: jest.advanceTimersByTime}).hover(button);
    act(() => jest.advanceTimersByTime(1000));
    // Real timers drop pending fake ones, so run whatever else was scheduled.
    act(() => jest.runOnlyPendingTimers());
  } finally {
    jest.useRealTimers();
  }
  await waitFor(() => expect(button).toBeEnabled(), {timeout: 2000});
  return button;
}
