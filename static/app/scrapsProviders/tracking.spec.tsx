import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {Button} from '@sentry/scraps/button';

import {localStorageWrapper} from 'sentry/utils/localStorage';

import {SentryTrackingProvider} from './tracking';

describe('SentryTrackingProvider without getsentry', () => {
  let log: jest.SpyInstance;

  beforeEach(() => {
    log = jest.spyOn(console, 'log').mockImplementation(() => {});
    localStorageWrapper.setItem('DEBUG_ANALYTICS', '1');
  });

  afterEach(() => {
    localStorageWrapper.removeItem('DEBUG_ANALYTICS');
    jest.restoreAllMocks();
  });

  it('logs clicks on buttons that declare an analytics event', async () => {
    render(
      <SentryTrackingProvider>
        <Button analyticsEventKey="test.clicked" analyticsEventName="Test: Clicked">
          Save
        </Button>
      </SentryTrackingProvider>
    );

    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    expect(log).toHaveBeenCalledTimes(1);
    expect(log).toHaveBeenCalledWith(
      expect.any(String),
      expect.any(String),
      expect.any(String),
      'test.clicked "Test: Clicked"',
      expect.any(String),
      'not sent (no analytics destinations)',
      expect.objectContaining({clickType: 'button'})
    );
  });

  it('does not log clicks on buttons without an analytics event', async () => {
    render(
      <SentryTrackingProvider>
        <Button>Save</Button>
      </SentryTrackingProvider>
    );

    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    expect(log).not.toHaveBeenCalled();
  });
});
