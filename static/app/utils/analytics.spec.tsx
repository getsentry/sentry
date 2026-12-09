import {waitFor} from 'sentry-test/reactTestingLibrary';

describe('trackAnalytics', () => {
  const rawTrackAnalyticsEvent = jest.fn();

  // The loaded event names are module state, start every test from a page
  // that has not loaded them yet
  async function loadTrackAnalytics() {
    const {registerOverride} = await import('sentry/overrideRegistry');
    registerOverride('analytics:raw-track-event', rawTrackAnalyticsEvent);
    const {trackAnalytics} = await import('./analytics');
    return trackAnalytics;
  }

  function pendingEventName(call: number): Promise<string | null> {
    return rawTrackAnalyticsEvent.mock.calls[call][0].pendingEventName;
  }

  beforeEach(() => {
    jest.resetModules();
    rawTrackAnalyticsEvent.mockClear();
  });

  afterEach(() => {
    jest.dontMock('./analytics/allEventMap');
    jest.restoreAllMocks();
  });

  it('hands events over right away, with a name that resolves on the first interaction', async () => {
    const trackAnalytics = await loadTrackAnalytics();

    jest.spyOn(Date, 'now').mockReturnValue(1000);
    trackAnalytics('breadcrumbs.link.clicked', {organization: null});
    trackAnalytics('breadcrumbs.menu.opened', {organization: null}, {time: 5});

    expect(rawTrackAnalyticsEvent).toHaveBeenCalledTimes(2);
    expect(rawTrackAnalyticsEvent).toHaveBeenNthCalledWith(
      1,
      {
        eventKey: 'breadcrumbs.link.clicked',
        eventName: null,
        pendingEventName: expect.any(Promise),
        organization: null,
      },
      {time: 1000}
    );
    expect(rawTrackAnalyticsEvent).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({eventKey: 'breadcrumbs.menu.opened', eventName: null}),
      {time: 5}
    );

    // The event names must not be fetched before the user does something
    const resolved = jest.fn();
    pendingEventName(0).then(resolved);
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(resolved).not.toHaveBeenCalled();

    window.dispatchEvent(new Event('pointerdown'));

    await expect(pendingEventName(0)).resolves.toBe('Breadcrumbs: Link Clicked');
    await expect(pendingEventName(1)).resolves.toBe('Breadcrumbs: Menu Opened');
  });

  it('sends events with their name once the event names are loaded', async () => {
    const trackAnalytics = await loadTrackAnalytics();
    trackAnalytics('breadcrumbs.link.clicked', {organization: null});
    window.dispatchEvent(new Event('keydown'));
    await pendingEventName(0);

    trackAnalytics('breadcrumbs.menu.opened', {organization: null});

    expect(rawTrackAnalyticsEvent).toHaveBeenLastCalledWith(
      {
        eventKey: 'breadcrumbs.menu.opened',
        eventName: 'Breadcrumbs: Menu Opened',
        organization: null,
      },
      undefined
    );
  });

  it('fetches the event names again on the next interaction after a failed load', async () => {
    let failures = 1;
    jest.doMock('./analytics/allEventMap', () => {
      if (failures-- > 0) {
        throw new Error('ChunkLoadError');
      }
      return jest.requireActual('./analytics/allEventMap');
    });
    const trackAnalytics = await loadTrackAnalytics();
    trackAnalytics('breadcrumbs.link.clicked', {organization: null});
    const resolved = jest.fn();
    pendingEventName(0).then(resolved);

    window.dispatchEvent(new Event('pointerdown'));
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(resolved).not.toHaveBeenCalled();

    // No further event is tracked, the waiting one must still get its name
    window.dispatchEvent(new Event('pointerdown'));

    await waitFor(() =>
      expect(resolved).toHaveBeenCalledWith('Breadcrumbs: Link Clicked')
    );
  });
});
