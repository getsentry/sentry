import {act} from 'react';
import {createPortal} from 'react-dom';
import {UserFixture} from 'sentry-fixture/user';

import {cleanup, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {ConfigStore} from 'sentry/stores/configStore';
import {
  setAnalyticsXRayCapturing,
  recordAnalyticsXRayEvent,
  registerAnalyticsEventMap,
  setAnalyticsXRayEnabled,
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

  it('badges only the controls inside an open modal', async () => {
    render(
      <div>
        <button type="button" onClick={() => trackSomething('test_area.row_opened')}>
          Open row
        </button>
        <div role="dialog" aria-modal="true">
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

    await userEvent.hover(screen.getByRole('button', {name: 'Open row'}));
    expect(screen.queryByText(/test_area\.row_opened/)).not.toBeInTheDocument();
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

describe('AnalyticsXRayOverlay areas', () => {
  // jsdom does no layout and has no Range#getBoundingClientRect.
  const originalRangeRect = Range.prototype.getBoundingClientRect;
  let measuredText: string[] = [];

  beforeEach(() => {
    // Give each area a visible box, placed by its text so separate areas get
    // separate boxes.
    Range.prototype.getBoundingClientRect = function (this: Range) {
      const text = this.cloneContents().textContent ?? '';
      measuredText.push(text);
      return new DOMRect(20, text.includes('Replays') ? 200 : 100, 100, 30);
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
