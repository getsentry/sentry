import {act} from 'react';
import {createPortal} from 'react-dom';
import {UserFixture} from 'sentry-fixture/user';

import {cleanup, render, screen} from 'sentry-test/reactTestingLibrary';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {ConfigStore} from 'sentry/stores/configStore';
import {setAnalyticsXRayEnabled} from 'sentry/utils/analytics/analyticsXRay';

import {AnalyticsXRayOverlay} from './analyticsXRayOverlay';

function rect(top: number): DOMRect {
  return new DOMRect(20, top, 100, 30);
}

describe('AnalyticsXRayOverlay', () => {
  // jsdom does no layout and has no Range#getBoundingClientRect.
  const originalRangeRect = Range.prototype.getBoundingClientRect;
  let measuredText: string[] = [];

  beforeEach(() => {
    // Give each area a visible box, placed by its text so separate areas get
    // separate boxes.
    Range.prototype.getBoundingClientRect = function (this: Range) {
      const text = this.cloneContents().textContent ?? '';
      measuredText.push(text);
      return rect(text.includes('Replays') ? 200 : 100);
    };
    // AnalyticsArea renders its markers only while the mode is on for an
    // employee.
    ConfigStore.set(
      'user',
      UserFixture({emails: [{id: '1', email: 'employee@sentry.io', is_verified: true}]})
    );
    act(() => setAnalyticsXRayEnabled(true));
    measuredText = [];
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
      Range.prototype.getBoundingClientRect = originalRangeRect;
      setAnalyticsXRayEnabled(false);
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

  it('labels the inner area when it overrides a longer parent name', async () => {
    render(
      <div>
        <AnalyticsArea name="feedback.details.activity">
          <AnalyticsArea name="my-modal" overrideParent>
            <div>Feedback details</div>
          </AnalyticsArea>
        </AnalyticsArea>
        <AnalyticsXRayOverlay />
      </div>
    );

    expect(await screen.findByText('area: my-modal')).toBeInTheDocument();
    expect(screen.queryByText('area: feedback.details.activity')).not.toBeInTheDocument();
  });

  it('draws only the areas inside an open modal', async () => {
    render(
      <div>
        <AnalyticsArea name="feedback">
          <div>Feedback list</div>
        </AnalyticsArea>
        <div role="dialog" aria-modal="true">
          <AnalyticsArea name="replays">
            <div>Replays list</div>
          </AnalyticsArea>
        </div>
        <AnalyticsXRayOverlay />
      </div>
    );

    expect(await screen.findByText('area: replays')).toBeInTheDocument();
    expect(screen.queryByText('area: feedback')).not.toBeInTheDocument();
  });

  it('outlines an area rendered into a portal, like a modal', async () => {
    render(
      <div>
        {createPortal(
          <AnalyticsArea name="my-modal" overrideParent>
            <div>Modal body</div>
          </AnalyticsArea>,
          document.body
        )}
        <AnalyticsXRayOverlay />
      </div>
    );

    expect(await screen.findByText('area: my-modal')).toBeInTheDocument();
  });

  it('measures only the area itself, not content it portals elsewhere', async () => {
    render(
      <div>
        <AnalyticsArea name="feedback">
          <div>Feedback list</div>
          {createPortal(<div>Menu item</div>, document.body)}
        </AnalyticsArea>
        <AnalyticsXRayOverlay />
      </div>
    );

    expect(await screen.findByText('area: feedback')).toBeInTheDocument();
    expect(measuredText).toContain('Feedback list');
    expect(measuredText.some(text => text.includes('Menu item'))).toBe(false);
  });
});
