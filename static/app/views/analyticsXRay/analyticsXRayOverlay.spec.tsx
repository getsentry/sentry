import {cleanup, render, screen} from 'sentry-test/reactTestingLibrary';

import {AnalyticsArea} from 'sentry/components/analyticsArea';

import {AnalyticsXRayOverlay} from './analyticsXRayOverlay';

function rect(top: number): DOMRect {
  return new DOMRect(20, top, 100, 30);
}

describe('AnalyticsXRayOverlay', () => {
  beforeEach(() => {
    // jsdom does no layout; give each element a visible box, placed by its
    // text so separate areas get separate boxes.
    jest.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (
      this: Element
    ) {
      return rect(this.textContent?.includes('Replays') ? 200 : 100);
    });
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
      jest.restoreAllMocks();
    }
  });

  it('outlines each mounted AnalyticsArea with its full name', async () => {
    render(
      <div>
        <AnalyticsArea name="feedback">
          <div>Feedback list</div>
        </AnalyticsArea>
        <AnalyticsArea name="replays">
          <div>Replays list</div>
        </AnalyticsArea>
        <AnalyticsXRayOverlay />
      </div>
    );

    expect(await screen.findByText('area: feedback')).toBeInTheDocument();
    expect(screen.getByText('area: replays')).toBeInTheDocument();
  });

  it('labels nested areas that wrap the same nodes with the most specific name', async () => {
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

    expect(await screen.findByText('area: feedback.details')).toBeInTheDocument();
    expect(screen.queryByText('area: feedback')).not.toBeInTheDocument();
  });
});
