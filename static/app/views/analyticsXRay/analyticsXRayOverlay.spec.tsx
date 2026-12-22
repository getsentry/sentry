import {act} from 'react';
import {createPortal} from 'react-dom';
import {UserFixture} from 'sentry-fixture/user';

import {cleanup, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {Button, LinkButton} from '@sentry/scraps/button';
import {Link} from '@sentry/scraps/link';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {SentryTrackingProvider} from 'sentry/scrapsProviders/tracking';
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
    act(() => setAnalyticsXRayEnabled('areas', true));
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
      setAnalyticsXRayEnabled('areas', false);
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
        <AnalyticsXRayOverlay showAreas showButtons={false} />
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
        <AnalyticsXRayOverlay showAreas showButtons={false} />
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
        <AnalyticsXRayOverlay showAreas showButtons={false} />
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
        <AnalyticsXRayOverlay showAreas showButtons={false} />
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
        <AnalyticsXRayOverlay showAreas showButtons={false} />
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
        <AnalyticsXRayOverlay showAreas showButtons={false} />
      </div>
    );

    expect(await screen.findByText('area: feedback')).toBeInTheDocument();
    expect(measuredText).toContain('Feedback list');
    expect(measuredText.some(text => text.includes('Menu item'))).toBe(false);
  });
});

describe('AnalyticsXRayOverlay buttons', () => {
  beforeEach(() => {
    // jsdom does no layout; every element would be skipped as off screen.
    jest
      .spyOn(Element.prototype, 'getBoundingClientRect')
      .mockReturnValue(new DOMRect(20, 100, 100, 30));
    ConfigStore.set(
      'user',
      UserFixture({emails: [{id: '1', email: 'employee@sentry.io', is_verified: true}]})
    );
    // SentryTrackingProvider adds the data attributes while this mode is on.
    act(() => setAnalyticsXRayEnabled('buttons', true));
    jest.useFakeTimers({advanceTimers: true});
  });

  afterEach(() => {
    try {
      cleanup();
      jest.runOnlyPendingTimers();
    } finally {
      jest.useRealTimers();
      jest.restoreAllMocks();
      setAnalyticsXRayEnabled('buttons', false);
    }
  });

  it('names the event a button sends before it is clicked', async () => {
    render(
      <SentryTrackingProvider>
        <Button analyticsEventKey="test.saved" analyticsEventName="Test: Saved">
          Save
        </Button>
        <AnalyticsXRayOverlay showAreas={false} showButtons />
      </SentryTrackingProvider>
    );

    await userEvent.hover(screen.getByRole('button', {name: 'Save'}));

    expect(
      await screen.findByText('on click: test.saved "Test: Saved"')
    ).toBeInTheDocument();
  });

  it('shows the default event for a button without analytics props', async () => {
    render(
      <SentryTrackingProvider>
        <Button>Refresh</Button>
        <AnalyticsXRayOverlay showAreas={false} showButtons />
      </SentryTrackingProvider>
    );

    await userEvent.hover(screen.getByRole('button', {name: 'Refresh'}));

    expect(
      await screen.findByText('on click: button_click.<page path> (Reload only)')
    ).toBeInTheDocument();
  });

  it('labels tracked link buttons and skips links that send nothing', async () => {
    render(
      <SentryTrackingProvider>
        <LinkButton to="/issues/" analyticsEventKey="test.issues_opened">
          Issues
        </LinkButton>
        <Link to="/settings/">Settings</Link>
        <AnalyticsXRayOverlay showAreas={false} showButtons />
      </SentryTrackingProvider>
    );

    await userEvent.hover(screen.getByRole('button', {name: 'Issues'}));
    expect(
      await screen.findByText('on click: test.issues_opened (Reload only)')
    ).toBeInTheDocument();

    await userEvent.hover(screen.getByRole('link', {name: 'Settings'}));
    expect(screen.queryByText(/on click:/)).not.toBeInTheDocument();
  });

  it('labels a link with only an event name as Amplitude only', async () => {
    render(
      <SentryTrackingProvider>
        <LinkButton to="/settings/seer/" analyticsEventName="Seer: Configure Clicked">
          Configure Now
        </LinkButton>
        <AnalyticsXRayOverlay showAreas={false} showButtons />
      </SentryTrackingProvider>
    );

    await userEvent.hover(screen.getByRole('button', {name: 'Configure Now'}));

    expect(
      await screen.findByText('on click: "Seer: Configure Clicked" (Amplitude only)')
    ).toBeInTheDocument();
  });

  it('draws only the buttons inside an open modal', async () => {
    render(
      <SentryTrackingProvider>
        <Button analyticsEventKey="test.row_opened">Open row</Button>
        <div role="dialog" aria-modal="true">
          <Button analyticsEventKey="test.saved">Save</Button>
        </div>
        <AnalyticsXRayOverlay showAreas={false} showButtons />
      </SentryTrackingProvider>
    );

    await userEvent.hover(screen.getByRole('button', {name: 'Save'}));
    expect(
      await screen.findByText('on click: test.saved (Reload only)')
    ).toBeInTheDocument();

    await userEvent.hover(screen.getByRole('button', {name: 'Open row'}));
    expect(screen.queryByText(/test\.row_opened/)).not.toBeInTheDocument();
  });

  it('skips disabled buttons, whose clicks are not tracked', async () => {
    render(
      <SentryTrackingProvider>
        <Button disabled analyticsEventKey="test.saved">
          Save
        </Button>
        <AnalyticsXRayOverlay showAreas={false} showButtons />
      </SentryTrackingProvider>
    );

    await userEvent.hover(screen.getByRole('button', {name: 'Save'}));

    expect(screen.queryByText(/on click:/)).not.toBeInTheDocument();
  });

  it('skips busy buttons, whose clicks are not tracked', async () => {
    render(
      <SentryTrackingProvider>
        <Button busy analyticsEventKey="test.saved">
          Save
        </Button>
        <AnalyticsXRayOverlay showAreas={false} showButtons />
      </SentryTrackingProvider>
    );

    await userEvent.hover(screen.getByRole('button', {name: 'Save'}));

    expect(screen.queryByText(/on click:/)).not.toBeInTheDocument();
  });
});
