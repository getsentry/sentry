import {EventFixture} from 'sentry-fixture/event';
import {GroupFixture} from 'sentry-fixture/group';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {IssueCategory, IssueType} from 'sentry/types/group';

import {SessionHealthSessions, sessionHealthTarget} from './sessionHealthSessions';

function eventWith(evidenceData: Record<string, any>) {
  return EventFixture({
    dateCreated: '2026-12-22T12:00:00Z',
    occurrence: {
      evidenceData,
      evidenceDisplay: [],
      eventId: '1',
      fingerprint: [],
      id: '1',
      issueTitle: '',
      subtitle: '',
      resourceId: '',
      type: 12002,
      detectionTime: '',
    },
  });
}

describe('sessionHealthTarget', () => {
  it("narrows to a regression's cohort and release, with its marker", () => {
    const target = sessionHealthTarget(
      eventWith({
        kind: 'marker',
        markerId: '1',
        release: 'web-shop@2.4.0',
        split: [{key: 'browser.name', value: 'Safari'}],
        windowEnd: '2026-12-22T12:52:24+00:00',
      })
    );
    expect(target).toEqual({
      query: 'browser.name:Safari release:web-shop@2.4.0',
      controlQuery: null,
      marker: '1',
      range: {start: '2026-12-21T12:52:24', end: '2026-12-22T12:52:24'},
    });
  });

  it("narrows to a monitor's cohort over its window", () => {
    const target = sessionHealthTarget(
      eventWith({
        cohort: 'acme-logistics',
        config: {groupBy: 'account.id', query: 'has:account.id', timeWindow: 3600},
      })
    );
    expect(target?.query).toBe('has:account.id account.id:acme-logistics');
    expect(target?.range).toEqual({
      start: '2026-12-22T11:00:00',
      end: '2026-12-22T12:00:00',
    });
  });

  it('compares a guardrail with the flag on and off', () => {
    const target = sessionHealthTarget(
      eventWith({
        kind: 'flag_guardrail',
        flag: 'fast_checkout',
        cohort: ['browser.name', 'Firefox'],
        release: 'web-shop@2.5.0',
        treatment: {value: 'true'},
        config: {timeWindow: 21600},
      })
    );
    expect(target?.query).toBe(
      'browser.name:Firefox release:web-shop@2.5.0 flags.fast_checkout:true'
    );
    expect(target?.controlQuery).toBe(
      'browser.name:Firefox release:web-shop@2.5.0 flags.fast_checkout:false'
    );
  });
});

describe('SessionHealthSessions', () => {
  it('links to the sessions and users with the issue to come back to', () => {
    const project = ProjectFixture({id: '4'});
    const group = GroupFixture({
      id: '76',
      issueType: IssueType.SESSION_HEALTH,
      issueCategory: IssueCategory.METRIC,
    });
    render(
      <SessionHealthSessions
        event={eventWith({
          cohort: 'Safari',
          config: {groupBy: 'browser.name', markerId: '1', timeWindow: 86400},
        })}
        group={group}
        project={project}
      />
    );
    const sessions = screen.getByRole('button', {name: 'Open in Sessions'});
    expect(sessions).toHaveAttribute(
      'href',
      expect.stringContaining('/explore/sessions/?')
    );
    const href = sessions.getAttribute('href')!;
    expect(href).toContain('issue=76');
    expect(href).toContain('marker=1');
    expect(href).toContain('query=browser.name%3ASafari');
    expect(screen.getByRole('button', {name: 'Affected users'})).toHaveAttribute(
      'href',
      expect.stringContaining('/explore/users/?')
    );
  });

  it('is not shown on other issues', () => {
    const {container} = render(
      <SessionHealthSessions
        event={eventWith({})}
        group={GroupFixture({issueType: IssueType.ERROR})}
        project={ProjectFixture()}
      />
    );
    expect(container).toBeEmptyDOMElement();
  });
});
