import {regressionAnnotations, regressionAt, regressionQuery} from './regressions';
import type {SessionRegression} from './types';

function RegressionFixture(params: Partial<SessionRegression> = {}): SessionRegression {
  return {
    id: '45',
    shortId: 'WEB-SHOP-E',
    projectId: 4,
    title: 'Errored',
    subtitle: 'Errored +7.9 pts in web-shop@2.4.0: 10.1% vs 2.2% over the previous week',
    status: 'ongoing',
    priority: 50,
    firstSeen: '2026-12-22T09:00:00+00:00',
    lastSeen: '2026-12-22T09:00:00+00:00',
    release: 'web-shop@2.4.0',
    split: [
      {key: 'flags.new_checkout', value: 'true'},
      {key: 'browser.name', value: 'Safari'},
    ],
    openPeriods: [{start: '2026-12-22T09:00:00+00:00', end: null}],
    ...params,
  };
}

const NINE = new Date('2026-12-22T09:00:00+00:00').getTime();
const HOUR = 60 * 60 * 1000;

describe('regressionQuery', () => {
  it("adds the cohort and the release to the page's query", () => {
    expect(regressionQuery('environment:production', RegressionFixture())).toBe(
      'environment:production flags.new_checkout:true browser.name:Safari release:web-shop@2.4.0'
    );
  });

  it('replaces a filter on the same key rather than adding a second', () => {
    expect(
      regressionQuery(
        'browser.name:Chrome',
        RegressionFixture({
          release: null,
          split: [{key: 'browser.name', value: 'Safari'}],
        })
      )
    ).toBe('browser.name:Safari');
  });
});

describe('regressionAnnotations', () => {
  it('pins one marker per open period, ongoing while unresolved', () => {
    const [annotation] = regressionAnnotations([RegressionFixture()]);
    expect(annotation).toEqual(
      expect.objectContaining({
        start: NINE,
        end: 'ongoing',
        pinned: true,
        title: 'Session regression: Errored (WEB-SHOP-E)',
      })
    );
  });

  it('ends a resolved one where it closed', () => {
    const [annotation] = regressionAnnotations([
      RegressionFixture({
        status: 'resolved',
        openPeriods: [
          {start: '2026-12-22T09:00:00+00:00', end: '2026-12-22T10:00:00+00:00'},
        ],
      }),
    ]);
    expect(annotation).toEqual(
      expect.objectContaining({
        end: NINE + HOUR,
        title: 'Session regression: Errored (WEB-SHOP-E, resolved)',
      })
    );
  });
});

describe('regressionAt', () => {
  const opened = RegressionFixture();
  const older = RegressionFixture({
    id: '30',
    openPeriods: [{start: '2026-12-17T09:00:00+00:00', end: null}],
  });

  it('finds the regression that opened in the clicked bucket', () => {
    expect(regressionAt([older, opened], NINE, NINE + HOUR)).toBe(opened);
  });

  it('falls back to one open during the bucket', () => {
    expect(regressionAt([older, opened], NINE - 2 * HOUR, NINE - HOUR)).toBe(older);
  });

  it('finds nothing outside every open period', () => {
    expect(
      regressionAt(
        [opened],
        new Date('2026-12-20T00:00:00Z').getTime(),
        new Date('2026-12-20T01:00:00Z').getTime()
      )
    ).toBeUndefined();
  });
});
