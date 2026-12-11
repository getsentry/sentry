import {act} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {
  clearCapturedAnalyticsEvents,
  getKnownAnalyticsEvents,
  recordAnalyticsXRayEvent,
  registerAnalyticsEventMap,
  useCapturedAnalyticsEvents,
} from './analyticsXRay';

function CapturedEvents() {
  const events = useCapturedAnalyticsEvents();
  return (
    <ul>
      {events.map(event => (
        <li key={event.id}>
          {event.eventKey} {event.target?.textContent ?? 'no target'}{' '}
          {JSON.stringify(event.params)}
        </li>
      ))}
    </ul>
  );
}

describe('analyticsXRay', () => {
  let consoleLog: jest.SpyInstance;

  beforeEach(() => {
    // Every recorded event is printed; keep test output quiet.
    consoleLog = jest.spyOn(console, 'log').mockImplementation(() => {});
  });

  afterEach(() => {
    act(() => clearCapturedAnalyticsEvents());
    jest.restoreAllMocks();
  });

  it('merges every registered event map into the known events', () => {
    registerAnalyticsEventMap({'first_area.opened': 'First Area: Opened'});
    registerAnalyticsEventMap({'second_area.closed': null});

    const known = getKnownAnalyticsEvents();
    expect(known.get('first_area.opened')).toBe('First Area: Opened');
    expect(known.get('second_area.closed')).toBeNull();
  });

  it('ties an event tracked from a click handler to the clicked element', async () => {
    render(
      <div>
        <button
          type="button"
          onClick={() => recordAnalyticsXRayEvent({eventKey: 'test_area.saved'})}
        >
          Save
        </button>
        <CapturedEvents />
      </div>
    );

    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    expect(screen.getByRole('listitem')).toHaveTextContent('test_area.saved Save');
  });

  it('prints each event to the console with its params and target', async () => {
    render(
      <button
        type="button"
        onClick={() =>
          recordAnalyticsXRayEvent({
            eventKey: 'test_area.saved',
            eventName: 'Test Area: Saved',
            count: 3,
          })
        }
      >
        Save
      </button>
    );

    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    expect(consoleLog).toHaveBeenCalledWith(
      expect.stringContaining('Analytics XRay'),
      expect.any(String),
      '',
      'test_area.saved',
      '"Test Area: Saved"',
      {params: {organization: undefined, count: 3}, target: screen.getByRole('button')}
    );
  });

  it('has no target for an event tracked outside an interaction', () => {
    render(<CapturedEvents />);

    act(() => recordAnalyticsXRayEvent({eventKey: 'test_area.rendered'}));

    expect(screen.getByRole('listitem')).toHaveTextContent(
      'test_area.rendered no target'
    );
  });

  it('keeps only the organization slug from a full organization', () => {
    render(<CapturedEvents />);

    act(() =>
      recordAnalyticsXRayEvent({
        eventKey: 'test_area.rendered',
        organization: OrganizationFixture({slug: 'org-slug'}),
        count: 3,
      })
    );

    expect(screen.getByRole('listitem')).toHaveTextContent(
      '{"organization":"org-slug","count":3}'
    );
  });
});
