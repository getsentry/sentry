import {cleanup, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {
  clearCapturedAnalyticsEvents,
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

describe('AnalyticsXRayOverlay', () => {
  beforeAll(() => {
    registerAnalyticsEventMap({'test_area.saved': 'Test Area: Saved'});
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
      clearCapturedAnalyticsEvents();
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
