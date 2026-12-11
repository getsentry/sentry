import {cleanup, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {
  setAnalyticsXRayCapturing,
  recordAnalyticsXRayEvent,
  registerAnalyticsEventMap,
} from 'sentry/utils/analytics/analyticsXRay';

import {AnalyticsXRayOverlay} from './analyticsXRayOverlay';

function rect(): DOMRect {
  return {
    top: 100,
    left: 20,
    width: 100,
    height: 30,
    bottom: 130,
    right: 120,
    x: 20,
    y: 100,
    toJSON: () => ({}),
  };
}

function trackSomething(_key: string) {}

function TrackedButton({
  children,
}: {
  analyticsEventKey: string;
  analyticsEventName: string;
  children: React.ReactNode;
}) {
  return <button type="button">{children}</button>;
}

describe('AnalyticsXRayOverlay', () => {
  beforeAll(() => {
    registerAnalyticsEventMap({
      'test_area.saved': 'Test Area: Saved',
      'test_area.row_opened': 'Test Area: Row Opened',
      'stack-trace.download_clicked': null,
      'performance_views.transactionEvents.sort': null,
    });
  });

  beforeEach(() => {
    // jsdom does no layout; every element would be skipped as invisible.
    jest.spyOn(Element.prototype, 'getBoundingClientRect').mockReturnValue(rect());
    // The overlay rescans on an interval; keep timers moving so a tick never
    // lands outside act().
    jest.useFakeTimers({advanceTimers: true});
  });

  afterEach(() => {
    try {
      cleanup();
      jest.runOnlyPendingTimers();
    } finally {
      jest.useRealTimers();
      setAnalyticsXRayCapturing(false);
      jest.restoreAllMocks();
    }
  });

  it('names the event a button can emit when it is hovered, before any click', async () => {
    render(
      <div>
        <button type="button" onClick={() => trackSomething('test_area.saved')}>
          Save
        </button>
        <AnalyticsXRayOverlay />
      </div>
    );

    await userEvent.hover(screen.getByRole('button', {name: 'Save'}));

    expect(
      await screen.findByText('on click: test_area.saved ("Test Area: Saved")')
    ).toBeInTheDocument();
  });

  it('treats analyticsEventName as the name of the key, not a second event', async () => {
    render(
      <div>
        <TrackedButton
          analyticsEventKey="test_area.saved"
          analyticsEventName="Test Area: Saved"
        >
          Save
        </TrackedButton>
        <AnalyticsXRayOverlay />
      </div>
    );

    await userEvent.hover(screen.getByRole('button', {name: 'Save'}));

    expect(
      await screen.findByText('on click: test_area.saved ("Test Area: Saved")')
    ).toBeInTheDocument();
  });

  it('finds keys with hyphens or capitals', async () => {
    render(
      <div>
        <button
          type="button"
          onClick={() => trackSomething('stack-trace.download_clicked')}
        >
          Download
        </button>
        <button
          type="button"
          onClick={() => trackSomething('performance_views.transactionEvents.sort')}
        >
          Sort
        </button>
        <AnalyticsXRayOverlay />
      </div>
    );

    await userEvent.hover(screen.getByRole('button', {name: 'Download'}));
    expect(
      await screen.findByText('on click: stack-trace.download_clicked')
    ).toBeInTheDocument();

    await userEvent.hover(screen.getByRole('button', {name: 'Sort'}));
    expect(
      await screen.findByText('on click: performance_views.transactionEvents.sort')
    ).toBeInTheDocument();
  });

  it('labels the innermost control when tracked controls are nested', async () => {
    render(
      <div>
        <div
          role="button"
          aria-label="Open row"
          onClick={() => trackSomething('test_area.row_opened')}
        >
          <button type="button" onClick={() => trackSomething('test_area.saved')}>
            Save
          </button>
        </div>
        <AnalyticsXRayOverlay />
      </div>
    );

    await userEvent.hover(screen.getByRole('button', {name: 'Save'}));

    expect(
      await screen.findByText('on click: test_area.saved ("Test Area: Saved")')
    ).toBeInTheDocument();
    expect(screen.queryByText(/test_area\.row_opened/)).not.toBeInTheDocument();
  });

  it('outlines each mounted AnalyticsArea with its full name', async () => {
    render(
      <div>
        <AnalyticsArea name="feedback">
          <AnalyticsArea name="details">
            <div>Feedback details</div>
          </AnalyticsArea>
        </AnalyticsArea>
        <AnalyticsXRayOverlay />
      </div>
    );

    // Both areas wrap the same nodes, so only the more specific one is drawn.
    expect(await screen.findByText('area: feedback.details')).toBeInTheDocument();
    expect(screen.queryByText('area: feedback')).not.toBeInTheDocument();
  });

  it('flashes the clicked element with the events it emitted', async () => {
    jest.spyOn(console, 'log').mockImplementation(() => {});
    render(
      <div>
        <button
          type="button"
          onClick={() => recordAnalyticsXRayEvent({eventKey: 'test_area.saved'})}
        >
          Save
        </button>
        <AnalyticsXRayOverlay />
      </div>
    );

    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    expect(await screen.findByText('fired: test_area.saved')).toBeInTheDocument();
  });
});
