import {
  SessionStatusCountByProjectInPeriodFixture,
  SessionStatusCountByReleaseInPeriodFixture,
  SessionTotalCountByProjectIn24hFixture,
  SessionUserStatusCountByReleaseInPeriodFixture,
  SesssionTotalCountByReleaseIn24hFixture,
  UserTotalCountByProjectIn24hFixture,
  UserTotalCountByReleaseIn24hFixture,
} from 'sentry-fixture/sessions';

import {initializeOrg} from 'sentry-test/initializeOrg';
import {act, render, waitFor} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {HealthStatsPeriodOption} from 'sentry/types/release';

import {ReleasesDisplayOption} from './releasesDisplayOptions';
import {ReleasesRequest, type ReleasesRequestRenderProps} from './releasesRequest';

describe('ReleasesRequest', () => {
  const {organization} = initializeOrg();
  const projectId = 123;
  const initialRouterConfig = {
    location: {
      pathname: '/organizations/org-slug/releases/',
      query: {project: [`${projectId}`]},
    },
  };
  const selection = {
    projects: [projectId],
    environments: [],
    datetime: {period: '14d', start: null, end: null, utc: false},
  };

  let requestForAutoHealthStatsPeriodSessionHistogram: jest.Mock;
  let requestForAutoTotalCountByProjectInPeriod: jest.Mock;
  let requestForAutoTotalCountByReleaseInPeriod: jest.Mock;

  beforeEach(() => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionStatusCountByReleaseInPeriodFixture(),
      match: [
        MockApiClient.matchQuery({
          query:
            'release:7a82c130be9143361f20bc77252df783cf91e4fc OR release:e102abb2c46e7fe8686441091005c12aed90da99',
          interval: '1d',
          statsPeriod: '14d',
          project: [`${projectId}`],
          field: ['sum(session)'],
          groupBy: ['project', 'release', 'session.status'],
        }),
      ],
    });

    requestForAutoHealthStatsPeriodSessionHistogram = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionStatusCountByProjectInPeriodFixture(),
      match: [
        MockApiClient.matchQuery({
          query: undefined,
          interval: '1d',
          statsPeriod: '14d',
          project: [`${projectId}`],
          field: ['sum(session)'],
          groupBy: ['project', 'session.status'],
        }),
      ],
    });

    requestForAutoTotalCountByProjectInPeriod = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionTotalCountByProjectIn24hFixture(),
      match: [
        MockApiClient.matchQuery({
          query: undefined,
          interval: '1d',
          statsPeriod: '14d',
          project: [`${projectId}`],
          field: ['sum(session)'],
          groupBy: ['project'],
        }),
      ],
    });

    requestForAutoTotalCountByReleaseInPeriod = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SesssionTotalCountByReleaseIn24hFixture(),
      match: [
        MockApiClient.matchQuery({
          query:
            'release:7a82c130be9143361f20bc77252df783cf91e4fc OR release:e102abb2c46e7fe8686441091005c12aed90da99',
          interval: '1d',
          statsPeriod: '14d',
          project: [`${projectId}`],
          field: ['sum(session)'],
          groupBy: ['project', 'release'],
        }),
      ],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sessions/`,
      body: SesssionTotalCountByReleaseIn24hFixture(),
      match: [
        MockApiClient.matchQuery({
          query:
            'release:7a82c130be9143361f20bc77252df783cf91e4fc OR release:e102abb2c46e7fe8686441091005c12aed90da99',
          interval: '1h',
          statsPeriod: '24h',
          project: [`${projectId}`],
          field: ['sum(session)'],
          groupBy: ['project', 'release'],
        }),
      ],
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionTotalCountByProjectIn24hFixture(),
      match: [
        MockApiClient.matchQuery({
          query: undefined,
          interval: '1h',
          statsPeriod: '24h',
          project: [`${projectId}`],
          field: ['sum(session)'],
          groupBy: ['project'],
        }),
      ],
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionUserStatusCountByReleaseInPeriodFixture(),
      match: [
        MockApiClient.matchQuery({
          query:
            'release:7a82c130be9143361f20bc77252df783cf91e4fc OR release:e102abb2c46e7fe8686441091005c12aed90da99',
          interval: '1d',
          statsPeriod: '14d',
          project: [`${projectId}`],
          field: ['count_unique(user)', 'sum(session)'],
          groupBy: ['project', 'release', 'session.status'],
        }),
      ],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sessions/`,
      body: UserTotalCountByReleaseIn24hFixture(),
      match: [
        MockApiClient.matchQuery({
          query:
            'release:7a82c130be9143361f20bc77252df783cf91e4fc OR release:e102abb2c46e7fe8686441091005c12aed90da99',
          interval: '1h',
          statsPeriod: '24h',
          project: [`${projectId}`],
          field: ['count_unique(user)'],
          groupBy: ['project', 'release'],
        }),
      ],
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: UserTotalCountByProjectIn24hFixture(),
      match: [
        MockApiClient.matchQuery({
          query: undefined,
          interval: '1h',
          statsPeriod: '24h',
          project: [`${projectId}`],
          field: ['count_unique(user)'],
          groupBy: ['project'],
        }),
      ],
    });
  });

  it('calculates correct session health data', async () => {
    let healthData!: ReleasesRequestRenderProps['getHealthData'];

    render(
      <ReleasesRequest
        releases={[
          '7a82c130be9143361f20bc77252df783cf91e4fc',
          'e102abb2c46e7fe8686441091005c12aed90da99',
        ]}
        organization={organization}
        display={[ReleasesDisplayOption.SESSIONS]}
        selection={selection}
      >
        {({getHealthData}) => {
          healthData = getHealthData;
          return null;
        }}
      </ReleasesRequest>,
      {initialRouterConfig}
    );

    await waitFor(() =>
      expect(
        healthData.getCrashCount(
          '7a82c130be9143361f20bc77252df783cf91e4fc',
          projectId,
          ReleasesDisplayOption.SESSIONS
        )
      ).toBe(492)
    );

    expect(
      healthData.getSessionCount('7a82c130be9143361f20bc77252df783cf91e4fc', projectId)
    ).toBe(204582);
    expect(
      healthData.getCrashFreeRate(
        '7a82c130be9143361f20bc77252df783cf91e4fc',
        projectId,
        ReleasesDisplayOption.SESSIONS
      )
    ).toBe(99.76);
    expect(
      healthData.get24hCountByRelease(
        '7a82c130be9143361f20bc77252df783cf91e4fc',
        projectId,
        ReleasesDisplayOption.SESSIONS
      )
    ).toBe(219826);
    expect(
      healthData.get24hCountByProject(projectId, ReleasesDisplayOption.SESSIONS)
    ).toBe(835965);
    expect(
      healthData.getTimeSeries(
        '7a82c130be9143361f20bc77252df783cf91e4fc',
        projectId,
        ReleasesDisplayOption.SESSIONS
      )
    ).toEqual([
      {
        data: [
          {name: 1615975200000, value: 0},
          {name: 1615978800000, value: 0},
          {name: 1615982400000, value: 0},
          {name: 1615986000000, value: 0},
          {name: 1615989600000, value: 0},
          {name: 1615993200000, value: 0},
          {name: 1615996800000, value: 0},
          {name: 1616000400000, value: 0},
          {name: 1616004000000, value: 0},
          {name: 1616007600000, value: 0},
          {name: 1616011200000, value: 0},
          {name: 1616014800000, value: 0},
          {name: 1616018400000, value: 0},
          {name: 1616022000000, value: 3444},
          {name: 1616025600000, value: 14912},
          {name: 1616029200000, value: 15649},
          {name: 1616032800000, value: 18019},
          {name: 1616036400000, value: 16726},
          {name: 1616040000000, value: 17540},
          {name: 1616043600000, value: 16970},
          {name: 1616047200000, value: 25015},
          {name: 1616050800000, value: 34686},
          {name: 1616054400000, value: 46434},
          {name: 1616058000000, value: 10431},
        ],
        seriesName: 'This Release',
      },
      {
        data: [
          {name: 1615975200000, value: 51284},
          {name: 1615978800000, value: 43820},
          {name: 1615982400000, value: 46981},
          {name: 1615986000000, value: 56929},
          {name: 1615989600000, value: 59999},
          {name: 1615993200000, value: 60476},
          {name: 1615996800000, value: 54145},
          {name: 1616000400000, value: 52642},
          {name: 1616004000000, value: 42917},
          {name: 1616007600000, value: 35787},
          {name: 1616011200000, value: 35036},
          {name: 1616014800000, value: 29287},
          {name: 1616018400000, value: 24815},
          {name: 1616022000000, value: 19815},
          {name: 1616025600000, value: 16334},
          {name: 1616029200000, value: 16415},
          {name: 1616032800000, value: 18961},
          {name: 1616036400000, value: 17512},
          {name: 1616040000000, value: 18149},
          {name: 1616043600000, value: 17585},
          {name: 1616047200000, value: 25725},
          {name: 1616050800000, value: 36365},
          {name: 1616054400000, value: 48104},
          {name: 1616058000000, value: 6882},
        ],
        seriesName: 'Total Project',
        z: 0,
      },
    ]);
    expect(
      healthData.getAdoption(
        '7a82c130be9143361f20bc77252df783cf91e4fc',
        projectId,
        ReleasesDisplayOption.SESSIONS
      )
    ).toBe(26.29607698886915);

    expect(
      healthData.getCrashCount(
        'e102abb2c46e7fe8686441091005c12aed90da99',
        projectId,
        ReleasesDisplayOption.SESSIONS
      )
    ).toBe(5);
    expect(
      healthData.getCrashFreeRate(
        'e102abb2c46e7fe8686441091005c12aed90da99',
        projectId,
        ReleasesDisplayOption.SESSIONS
      )
    ).toBe(99.921);
    expect(
      healthData.get24hCountByRelease(
        'e102abb2c46e7fe8686441091005c12aed90da99',
        projectId,
        ReleasesDisplayOption.SESSIONS
      )
    ).toBe(6320);
    expect(
      healthData.get24hCountByProject(projectId, ReleasesDisplayOption.SESSIONS)
    ).toBe(835965);
    expect(
      healthData.getTimeSeries(
        'e102abb2c46e7fe8686441091005c12aed90da99',
        projectId,
        ReleasesDisplayOption.SESSIONS
      )
    ).toEqual([
      {
        data: [
          {name: 1615975200000, value: 0},
          {name: 1615978800000, value: 0},
          {name: 1615982400000, value: 0},
          {name: 1615986000000, value: 0},
          {name: 1615989600000, value: 0},
          {name: 1615993200000, value: 0},
          {name: 1615996800000, value: 0},
          {name: 1616000400000, value: 0},
          {name: 1616004000000, value: 0},
          {name: 1616007600000, value: 0},
          {name: 1616011200000, value: 0},
          {name: 1616014800000, value: 0},
          {name: 1616018400000, value: 0},
          {name: 1616022000000, value: 5809},
          {name: 1616025600000, value: 400},
          {name: 1616029200000, value: 22},
          {name: 1616032800000, value: 26},
          {name: 1616036400000, value: 12},
          {name: 1616040000000, value: 19},
          {name: 1616043600000, value: 8},
          {name: 1616047200000, value: 0},
          {name: 1616050800000, value: 19},
          {name: 1616054400000, value: 5},
          {name: 1616058000000, value: 0},
        ],
        seriesName: 'This Release',
      },
      {
        data: [
          {name: 1615975200000, value: 51284},
          {name: 1615978800000, value: 43820},
          {name: 1615982400000, value: 46981},
          {name: 1615986000000, value: 56929},
          {name: 1615989600000, value: 59999},
          {name: 1615993200000, value: 60476},
          {name: 1615996800000, value: 54145},
          {name: 1616000400000, value: 52642},
          {name: 1616004000000, value: 42917},
          {name: 1616007600000, value: 35787},
          {name: 1616011200000, value: 35036},
          {name: 1616014800000, value: 29287},
          {name: 1616018400000, value: 24815},
          {name: 1616022000000, value: 19815},
          {name: 1616025600000, value: 16334},
          {name: 1616029200000, value: 16415},
          {name: 1616032800000, value: 18961},
          {name: 1616036400000, value: 17512},
          {name: 1616040000000, value: 18149},
          {name: 1616043600000, value: 17585},
          {name: 1616047200000, value: 25725},
          {name: 1616050800000, value: 36365},
          {name: 1616054400000, value: 48104},
          {name: 1616058000000, value: 6882},
        ],
        seriesName: 'Total Project',
        z: 0,
      },
    ]);
    expect(
      healthData.getAdoption(
        'e102abb2c46e7fe8686441091005c12aed90da99',
        projectId,
        ReleasesDisplayOption.SESSIONS
      )
    ).toBe(0.7560125124855706);

    expect(requestForAutoHealthStatsPeriodSessionHistogram).toHaveBeenCalledTimes(0);
  });

  it('does not count unhandled sessions twice in the session count', async () => {
    const release = '7a82c130be9143361f20bc77252df783cf91e4fc';
    const group = (status: string, count: number) => ({
      by: {project: projectId, release, 'session.status': status},
      totals: {'sum(session)': count},
      series: {'sum(session)': [count]},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: {
        ...SessionStatusCountByReleaseInPeriodFixture(),
        groups: [group('healthy', 10), group('errored', 3), group('unhandled', 3)],
      },
    });
    let healthData!: ReleasesRequestRenderProps['getHealthData'];

    render(
      <ReleasesRequest
        releases={[release]}
        organization={organization}
        display={[ReleasesDisplayOption.SESSIONS]}
        selection={selection}
      >
        {({getHealthData}) => {
          healthData = getHealthData;
          return null;
        }}
      </ReleasesRequest>,
      {initialRouterConfig}
    );

    await waitFor(() => expect(healthData.getSessionCount(release, projectId)).toBe(13));
  });

  it('does not count unhandled sessions twice in the crash free rate', async () => {
    const release = '7a82c130be9143361f20bc77252df783cf91e4fc';
    const group = (status: string, sessions: number, users: number) => ({
      by: {project: projectId, release, 'session.status': status},
      totals: {'sum(session)': sessions, 'count_unique(user)': users},
      series: {'sum(session)': [sessions], 'count_unique(user)': [users]},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: {...SessionStatusCountByReleaseInPeriodFixture(), groups: []},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: {
        ...SessionStatusCountByReleaseInPeriodFixture(),
        groups: [
          group('healthy', 13, 3),
          group('errored', 4, 4),
          group('crashed', 1, 1),
          group('abnormal', 2, 2),
          group('unhandled', 3, 3),
        ],
      },
      match: [
        MockApiClient.matchQuery({groupBy: ['project', 'release', 'session.status']}),
      ],
    });
    let healthData!: ReleasesRequestRenderProps['getHealthData'];

    render(
      <ReleasesRequest
        releases={[release]}
        organization={organization}
        display={[ReleasesDisplayOption.SESSIONS, ReleasesDisplayOption.USERS]}
        selection={selection}
      >
        {({getHealthData}) => {
          healthData = getHealthData;
          return null;
        }}
      </ReleasesRequest>,
      {initialRouterConfig}
    );

    // 1 crashed of 20 sessions and 1 of 10 users, not of 23 and 13
    await waitFor(() =>
      expect(
        healthData.getCrashFreeRate(release, projectId, ReleasesDisplayOption.SESSIONS)
      ).toBe(95)
    );
    expect(
      healthData.getCrashFreeRate(release, projectId, ReleasesDisplayOption.USERS)
    ).toBe(90);
  });

  it('calculates correct user health data', async () => {
    let healthData!: ReleasesRequestRenderProps['getHealthData'];

    render(
      <ReleasesRequest
        releases={[
          '7a82c130be9143361f20bc77252df783cf91e4fc',
          'e102abb2c46e7fe8686441091005c12aed90da99',
        ]}
        organization={organization}
        display={[ReleasesDisplayOption.USERS]}
        selection={selection}
      >
        {({getHealthData}) => {
          healthData = getHealthData;
          return null;
        }}
      </ReleasesRequest>,
      {initialRouterConfig}
    );

    await waitFor(() =>
      expect(
        healthData.getCrashCount(
          '7a82c130be9143361f20bc77252df783cf91e4fc',
          projectId,
          ReleasesDisplayOption.SESSIONS
        )
      ).toBe(492)
    );

    expect(
      healthData.getCrashFreeRate(
        '7a82c130be9143361f20bc77252df783cf91e4fc',
        projectId,
        ReleasesDisplayOption.USERS
      )
    ).toBe(99.908);
    expect(
      healthData.get24hCountByRelease(
        '7a82c130be9143361f20bc77252df783cf91e4fc',
        projectId,
        ReleasesDisplayOption.USERS
      )
    ).toBe(56826);
    expect(healthData.get24hCountByProject(projectId, ReleasesDisplayOption.USERS)).toBe(
      140965
    );
    expect(
      healthData.getTimeSeries(
        '7a82c130be9143361f20bc77252df783cf91e4fc',
        projectId,
        ReleasesDisplayOption.USERS
      )
    ).toEqual([
      {
        data: [
          {name: 1615975200000, value: 0},
          {name: 1615978800000, value: 0},
          {name: 1615982400000, value: 0},
          {name: 1615986000000, value: 0},
          {name: 1615989600000, value: 0},
          {name: 1615993200000, value: 0},
          {name: 1615996800000, value: 0},
          {name: 1616000400000, value: 0},
          {name: 1616004000000, value: 0},
          {name: 1616007600000, value: 0},
          {name: 1616011200000, value: 0},
          {name: 1616014800000, value: 0},
          {name: 1616018400000, value: 0},
          {name: 1616022000000, value: 444},
          {name: 1616025600000, value: 4912},
          {name: 1616029200000, value: 5649},
          {name: 1616032800000, value: 8019},
          {name: 1616036400000, value: 6726},
          {name: 1616040000000, value: 7540},
          {name: 1616043600000, value: 6970},
          {name: 1616047200000, value: 5015},
          {name: 1616050800000, value: 4686},
          {name: 1616054400000, value: 6434},
          {name: 1616058000000, value: 431},
        ],
        seriesName: 'This Release',
      },
      {
        data: [
          {name: 1615975200000, value: 1284},
          {name: 1615978800000, value: 3820},
          {name: 1615982400000, value: 6981},
          {name: 1615986000000, value: 6929},
          {name: 1615989600000, value: 9999},
          {name: 1615993200000, value: 1476},
          {name: 1615996800000, value: 4145},
          {name: 1616000400000, value: 2642},
          {name: 1616004000000, value: 2917},
          {name: 1616007600000, value: 5787},
          {name: 1616011200000, value: 5036},
          {name: 1616014800000, value: 9287},
          {name: 1616018400000, value: 4815},
          {name: 1616022000000, value: 9815},
          {name: 1616025600000, value: 6334},
          {name: 1616029200000, value: 6415},
          {name: 1616032800000, value: 8961},
          {name: 1616036400000, value: 7512},
          {name: 1616040000000, value: 8149},
          {name: 1616043600000, value: 7585},
          {name: 1616047200000, value: 5725},
          {name: 1616050800000, value: 6365},
          {name: 1616054400000, value: 8104},
          {name: 1616058000000, value: 882},
        ],
        seriesName: 'Total Project',
        z: 0,
      },
    ]);
    expect(
      healthData.getAdoption(
        '7a82c130be9143361f20bc77252df783cf91e4fc',
        projectId,
        ReleasesDisplayOption.USERS
      )
    ).toBe(40.31213421771362);

    expect(
      healthData.getCrashCount(
        'e102abb2c46e7fe8686441091005c12aed90da99',
        projectId,
        ReleasesDisplayOption.SESSIONS
      )
    ).toBe(5);
    expect(
      healthData.getCrashFreeRate(
        'e102abb2c46e7fe8686441091005c12aed90da99',
        projectId,
        ReleasesDisplayOption.USERS
      )
    ).toBe(99.87);
    expect(
      healthData.get24hCountByRelease(
        'e102abb2c46e7fe8686441091005c12aed90da99',
        projectId,
        ReleasesDisplayOption.USERS
      )
    ).toBe(850);
    expect(healthData.get24hCountByProject(projectId, ReleasesDisplayOption.USERS)).toBe(
      140965
    );
    expect(
      healthData.getTimeSeries(
        'e102abb2c46e7fe8686441091005c12aed90da99',
        projectId,
        ReleasesDisplayOption.USERS
      )
    ).toEqual([
      {
        data: [
          {name: 1615975200000, value: 0},
          {name: 1615978800000, value: 0},
          {name: 1615982400000, value: 0},
          {name: 1615986000000, value: 0},
          {name: 1615989600000, value: 0},
          {name: 1615993200000, value: 0},
          {name: 1615996800000, value: 0},
          {name: 1616000400000, value: 0},
          {name: 1616004000000, value: 0},
          {name: 1616007600000, value: 0},
          {name: 1616011200000, value: 0},
          {name: 1616014800000, value: 0},
          {name: 1616018400000, value: 0},
          {name: 1616022000000, value: 809},
          {name: 1616025600000, value: 0},
          {name: 1616029200000, value: 2},
          {name: 1616032800000, value: 6},
          {name: 1616036400000, value: 2},
          {name: 1616040000000, value: 9},
          {name: 1616043600000, value: 8},
          {name: 1616047200000, value: 0},
          {name: 1616050800000, value: 9},
          {name: 1616054400000, value: 5},
          {name: 1616058000000, value: 0},
        ],
        seriesName: 'This Release',
      },
      {
        data: [
          {name: 1615975200000, value: 1284},
          {name: 1615978800000, value: 3820},
          {name: 1615982400000, value: 6981},
          {name: 1615986000000, value: 6929},
          {name: 1615989600000, value: 9999},
          {name: 1615993200000, value: 1476},
          {name: 1615996800000, value: 4145},
          {name: 1616000400000, value: 2642},
          {name: 1616004000000, value: 2917},
          {name: 1616007600000, value: 5787},
          {name: 1616011200000, value: 5036},
          {name: 1616014800000, value: 9287},
          {name: 1616018400000, value: 4815},
          {name: 1616022000000, value: 9815},
          {name: 1616025600000, value: 6334},
          {name: 1616029200000, value: 6415},
          {name: 1616032800000, value: 8961},
          {name: 1616036400000, value: 7512},
          {name: 1616040000000, value: 8149},
          {name: 1616043600000, value: 7585},
          {name: 1616047200000, value: 5725},
          {name: 1616050800000, value: 6365},
          {name: 1616054400000, value: 8104},
          {name: 1616058000000, value: 882},
        ],
        seriesName: 'Total Project',
        z: 0,
      },
    ]);
    expect(
      healthData.getAdoption(
        'e102abb2c46e7fe8686441091005c12aed90da99',
        projectId,
        ReleasesDisplayOption.USERS
      )
    ).toBe(0.6029865569467598);
  });

  it('calculates correct session count histogram (auto period)', async () => {
    let healthData!: ReleasesRequestRenderProps['getHealthData'];

    render(
      <ReleasesRequest
        releases={[
          '7a82c130be9143361f20bc77252df783cf91e4fc',
          'e102abb2c46e7fe8686441091005c12aed90da99',
        ]}
        organization={organization}
        display={[ReleasesDisplayOption.SESSIONS]}
        selection={selection}
        healthStatsPeriod={HealthStatsPeriodOption.AUTO}
      >
        {({getHealthData}) => {
          healthData = getHealthData;
          return null;
        }}
      </ReleasesRequest>,
      {initialRouterConfig}
    );

    await waitFor(() =>
      expect(
        healthData.getAdoption(
          '7a82c130be9143361f20bc77252df783cf91e4fc',
          projectId,
          ReleasesDisplayOption.SESSIONS
        )
      ).toBe(26.29607698886915)
    );

    expect(
      healthData.getTimeSeries(
        '7a82c130be9143361f20bc77252df783cf91e4fc',
        projectId,
        ReleasesDisplayOption.SESSIONS
      )
    ).toEqual([
      {
        data: [
          {name: 1614902400000, value: 0},
          {name: 1614988800000, value: 0},
          {name: 1615075200000, value: 0},
          {name: 1615161600000, value: 0},
          {name: 1615248000000, value: 0},
          {name: 1615334400000, value: 0},
          {name: 1615420800000, value: 0},
          {name: 1615507200000, value: 0},
          {name: 1615593600000, value: 0},
          {name: 1615680000000, value: 0},
          {name: 1615766400000, value: 0},
          {name: 1615852800000, value: 0},
          {name: 1615939200000, value: 3446},
          {name: 1616025600000, value: 201136},
        ],
        seriesName: 'This Release',
      },
      {
        data: [
          {name: 1614902400000, value: 0},
          {name: 1614988800000, value: 0},
          {name: 1615075200000, value: 0},
          {name: 1615161600000, value: 0},
          {name: 1615248000000, value: 0},
          {name: 1615334400000, value: 0},
          {name: 1615420800000, value: 0},
          {name: 1615507200000, value: 0},
          {name: 1615593600000, value: 0},
          {name: 1615680000000, value: 0},
          {name: 1615766400000, value: 0},
          {name: 1615852800000, value: 0},
          {name: 1615939200000, value: 9268},
          {name: 1616025600000, value: 1083},
        ],
        seriesName: 'Total Project',
        z: 0,
      },
    ]);

    expect(requestForAutoHealthStatsPeriodSessionHistogram).toHaveBeenCalledTimes(1);
    expect(requestForAutoTotalCountByProjectInPeriod).toHaveBeenCalledTimes(1);
    expect(requestForAutoTotalCountByReleaseInPeriod).toHaveBeenCalledTimes(1);
  });

  it('requests sessions for the URL date range when the URL has absolute dates', async () => {
    const sessionsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionStatusCountByReleaseInPeriodFixture(),
    });

    render(
      <ReleasesRequest
        releases={['7a82c130be9143361f20bc77252df783cf91e4fc']}
        organization={organization}
        display={[ReleasesDisplayOption.SESSIONS]}
        selection={selection}
      >
        {() => null}
      </ReleasesRequest>,
      {
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/releases/',
            query: {
              project: `${projectId}`,
              environment: 'prod',
              start: '2021-03-01T00:00:00',
              end: '2021-03-08T00:00:00',
              query: 'ignored',
            },
          },
        },
      }
    );

    await waitFor(() => expect(sessionsRequest).toHaveBeenCalled());
    expect(sessionsRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/sessions/',
      expect.objectContaining({
        query: {
          query: 'release:7a82c130be9143361f20bc77252df783cf91e4fc',
          interval: '1d',
          start: '2021-03-01T00:00:00.000',
          end: '2021-03-08T00:00:00.000',
          utc: 'false',
          project: [`${projectId}`],
          environment: ['prod'],
          field: ['sum(session)'],
          groupBy: ['project', 'release', 'session.status'],
        },
      })
    );
  });

  it('refetches sessions only when a page filter param changes in the URL', async () => {
    const sessionsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionStatusCountByReleaseInPeriodFixture(),
    });

    const {router} = render(
      <ReleasesRequest
        releases={['7a82c130be9143361f20bc77252df783cf91e4fc']}
        organization={organization}
        display={[ReleasesDisplayOption.SESSIONS]}
        selection={selection}
      >
        {() => null}
      </ReleasesRequest>,
      {initialRouterConfig}
    );

    await waitFor(() => expect(sessionsRequest).toHaveBeenCalledTimes(3));

    act(() => {
      router.navigate(
        `/organizations/org-slug/releases/?project=${projectId}&cursor=0:100:0&query=foo`
      );
    });
    expect(sessionsRequest).toHaveBeenCalledTimes(3);

    act(() => {
      router.navigate(
        `/organizations/org-slug/releases/?project=${projectId}&cursor=0:100:0&query=foo&statsPeriod=7d`
      );
    });
    // The 24h requests override statsPeriod, so only the period request refetches
    await waitFor(() => expect(sessionsRequest).toHaveBeenCalledTimes(4));
    expect(sessionsRequest).toHaveBeenNthCalledWith(
      4,
      '/organizations/org-slug/sessions/',
      expect.objectContaining({query: expect.objectContaining({statsPeriod: '7d'})})
    );
  });

  it('keeps the current health data and does not refetch while releases reload', async () => {
    const sessionsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionStatusCountByReleaseInPeriodFixture(),
    });
    const release = '7a82c130be9143361f20bc77252df783cf91e4fc';
    let renderProps!: ReleasesRequestRenderProps;
    const makeElement = (releasesReloading: boolean) => (
      <ReleasesRequest
        releases={[release]}
        organization={organization}
        display={[ReleasesDisplayOption.SESSIONS]}
        selection={selection}
        releasesReloading={releasesReloading}
      >
        {props => {
          renderProps = props;
          return null;
        }}
      </ReleasesRequest>
    );
    const getCrashCount = () =>
      renderProps.getHealthData.getCrashCount(
        release,
        projectId,
        ReleasesDisplayOption.SESSIONS
      );

    const {rerender} = render(makeElement(false), {initialRouterConfig});
    await waitFor(() => expect(renderProps.isHealthLoading).toBe(false));
    expect(getCrashCount()).toBe(492);
    expect(sessionsRequest).toHaveBeenCalledTimes(3);

    rerender(makeElement(true));
    expect(renderProps.isHealthLoading).toBe(false);
    expect(getCrashCount()).toBe(492);
    expect(sessionsRequest).toHaveBeenCalledTimes(3);

    rerender(makeElement(false));
    await waitFor(() => expect(sessionsRequest).toHaveBeenCalledTimes(6));
  });

  it('shows one toast when several requests fail', async () => {
    const toastError = jest.spyOn(toast, 'error');
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      statusCode: 400,
      body: {detail: 'Invalid query'},
    });
    let renderProps!: ReleasesRequestRenderProps;

    render(
      <ReleasesRequest
        releases={['7a82c130be9143361f20bc77252df783cf91e4fc']}
        organization={organization}
        display={[ReleasesDisplayOption.SESSIONS]}
        selection={selection}
      >
        {props => {
          renderProps = props;
          return null;
        }}
      </ReleasesRequest>,
      {initialRouterConfig}
    );

    await waitFor(() => expect(renderProps.errored).toBe(true));
    expect(renderProps.isHealthLoading).toBe(false);
    expect(toastError).toHaveBeenCalledTimes(1);
    expect(toastError).toHaveBeenCalledWith('Invalid query');
  });
});
