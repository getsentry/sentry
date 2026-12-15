import {LocationFixture} from 'sentry-fixture/locationFixture';
import {ReleaseFixture} from 'sentry-fixture/release';
import {ThemeFixture} from 'sentry-fixture/theme';

import {
  act,
  cleanup,
  renderHookWithProviders,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {
  generateReleaseMarkLines,
  releaseMarkLinesLabels,
  useReleasePageDateZoom,
} from './utils';

const theme = ThemeFixture();

describe('releases/detail/utils', () => {
  describe('generateReleaseMarkLines', () => {
    const {created, adopted, unadopted} = releaseMarkLinesLabels;
    const location = LocationFixture();
    const release = ReleaseFixture();
    const project = release.projects[0]!;

    it('generates "Created" markline', () => {
      const marklines = generateReleaseMarkLines(release, project, theme, location);

      expect(marklines.map(markline => markline.seriesName)).toEqual([created]);
    });

    it('generates also Adoption marklines if exactly one env is selected', () => {
      const marklines = generateReleaseMarkLines(release, project, theme, {
        ...location,
        query: {environment: 'prod'},
      });

      expect(marklines).toEqual([
        expect.objectContaining({
          seriesName: created,
          data: [{name: 1584925320000, value: null}],
        }),
        expect.objectContaining({
          seriesName: adopted,
          data: [{name: 1585011750000, value: null}],
        }),
        expect.objectContaining({
          seriesName: unadopted,
          data: [{name: 1585015350000, value: null}],
        }),
      ]);
    });

    it('does not generate Adoption marklines for non-mobile projects', () => {
      const marklines = generateReleaseMarkLines(
        {...release, projects: [{...release.projects[0]!, platform: 'javascript'}]},
        {...project, platform: 'javascript'},
        theme,
        {...location, query: {environment: 'prod'}}
      );

      expect(marklines.map(markline => markline.seriesName)).toEqual([created]);
    });

    it('shows only marklines that are in current time window', () => {
      const marklines = generateReleaseMarkLines(release, project, theme, {
        ...location,
        query: {
          environment: 'prod',
          pageStart: '2020-03-24T01:00:30Z',
          pageEnd: '2020-03-24T01:03:30Z',
        },
      });

      expect(marklines.map(markline => markline.seriesName)).toEqual([adopted]);
    });

    it('generates marklines when the stats period is unitless and so measured in seconds', () => {
      const marklines = generateReleaseMarkLines(release, project, theme, {
        ...location,
        query: {statsPeriod: '3600'},
      });

      expect(marklines.map(markline => markline.seriesName)).toEqual([created]);
    });

    it('does not generate out-of-bounds marklines on ancient/clamped releases', () => {
      const marklines = generateReleaseMarkLines(
        {...release, dateCreated: '2010-03-24T01:00:30Z'},
        project,
        theme,
        location
      );

      expect(marklines).toEqual([]);
    });
  });

  describe('useReleasePageDateZoom', () => {
    const start = Date.UTC(2026, 6, 3, 11, 1);
    const end = Date.UTC(2026, 6, 3, 16, 55);

    it('pushes the zoomed range into the page date params when called', async () => {
      const onNuqsUrlUpdate = jest.fn();
      const {result, router} = renderHookWithProviders(useReleasePageDateZoom, {
        onNuqsUrlUpdate,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/releases/1.0.0/',
            query: {project: '1', pageStatsPeriod: '14d'},
          },
        },
      });

      act(() => result.current({start, end}));

      await waitFor(() =>
        expect(router.location.query).toEqual({
          project: '1',
          pageStart: '2026-07-03T11:01:00',
          pageEnd: '2026-07-03T16:55:00',
        })
      );
      expect(onNuqsUrlUpdate).toHaveBeenLastCalledWith(
        expect.objectContaining({options: expect.objectContaining({history: 'push'})})
      );
    });

    describe('with fake timers', () => {
      beforeEach(() => {
        jest.useFakeTimers();
      });

      afterEach(async () => {
        try {
          cleanup();
          await act(() => jest.runOnlyPendingTimersAsync());
        } finally {
          jest.useRealTimers();
        }
      });

      it('skips the URL update when the zoomed range matches the page date params', async () => {
        const onNuqsUrlUpdate = jest.fn();
        const {result} = renderHookWithProviders(useReleasePageDateZoom, {
          onNuqsUrlUpdate,
          initialRouterConfig: {
            location: {
              pathname: '/organizations/org-slug/releases/1.0.0/',
              query: {pageStart: '2026-07-03T11:01:00', pageEnd: '2026-07-03T16:55:00'},
            },
          },
        });

        act(() => result.current({start, end}));
        await act(() => jest.advanceTimersByTimeAsync(100));

        expect(onNuqsUrlUpdate).not.toHaveBeenCalled();
      });
    });
  });
});
