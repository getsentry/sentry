import {ProjectFixture} from 'sentry-fixture/project';

import {getProjectSignals, isDefaultPlatform, pickOnboardingProject} from './pickProject';

function project(slug: string, overrides: Parameters<typeof ProjectFixture>[0] = {}) {
  return ProjectFixture({
    id: slug,
    slug,
    platform: undefined,
    firstEvent: null,
    firstTransactionEvent: false,
    hasLogs: false,
    hasTraceMetrics: false,
    hasReplays: false,
    hasProfiles: false,
    dateCreated: '2026-01-01T00:00:00Z',
    ...overrides,
  });
}

describe('pickOnboardingProject', () => {
  it('asks to create a project when there are none', () => {
    expect(pickOnboardingProject([])).toEqual({kind: 'create', ranked: []});
  });

  it('keeps the only project', () => {
    const only = project('only');
    expect(pickOnboardingProject([only])).toMatchObject({kind: 'only', project: only});
  });

  it('prefers a project that sent its first error', () => {
    const pick = pickOnboardingProject([
      project('spans', {firstTransactionEvent: true}),
      project('errors', {firstEvent: '2026-02-01T00:00:00Z'}),
    ]);
    expect(pick).toMatchObject({kind: 'ranked', project: {slug: 'errors'}});
  });

  it('breaks a first-error tie with first span, then first log', () => {
    const pick = pickOnboardingProject([
      project('errors', {firstEvent: '2026-02-01T00:00:00Z'}),
      project('errors-logs', {firstEvent: '2026-02-01T00:00:00Z', hasLogs: true}),
      project('errors-spans', {
        firstEvent: '2026-02-01T00:00:00Z',
        firstTransactionEvent: true,
      }),
    ]);
    expect(pick.ranked.map(p => p.slug)).toEqual([
      'errors-spans',
      'errors-logs',
      'errors',
    ]);
  });

  it('falls back to a set platform, then the newest project', () => {
    const pick = pickOnboardingProject([
      project('old-default', {dateCreated: '2026-01-01T00:00:00Z'}),
      project('new-default', {dateCreated: '2026-03-01T00:00:00Z', platform: 'other'}),
      project('python', {dateCreated: '2026-02-01T00:00:00Z', platform: 'python'}),
    ]);
    expect(pick.ranked.map(p => p.slug)).toEqual([
      'python',
      'new-default',
      'old-default',
    ]);
  });
});

describe('isDefaultPlatform', () => {
  it('treats a missing platform and "other" as unpicked', () => {
    expect(isDefaultPlatform(undefined)).toBe(true);
    expect(isDefaultPlatform('other')).toBe(true);
    expect(isDefaultPlatform('javascript-react')).toBe(false);
  });
});

describe('getProjectSignals', () => {
  it('lists the data a project already received', () => {
    expect(
      getProjectSignals(
        project('p', {
          firstEvent: '2026-02-01T00:00:00Z',
          hasLogs: true,
          platform: 'python',
        })
      )
    ).toEqual(['first error', 'first log', 'has platform']);
  });
});
