import {MemberFixture} from 'sentry-fixture/member';
import {UserFixture} from 'sentry-fixture/user';

import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {useInvestigationViewers} from './presence';

const presenceUrl = '/organizations/org-slug/notebooks/investigation-1/presence/';
const viewer = UserFixture({id: '2', name: 'Alice Smith', email: 'alice@example.com'});

function mockPresence(total: number) {
  return MockApiClient.addMockResponse({
    url: presenceUrl,
    method: 'PUT',
    body: {
      heartbeatIntervalMs: 5000,
      total,
      viewers: total
        ? [{userId: viewer.id, lastSeen: '2024-01-01T00:00:00Z', active: false}]
        : [],
    },
  });
}

describe('useInvestigationViewers', () => {
  const bob = UserFixture({id: '3', name: 'Bob Diaz', email: 'bob@example.com'});

  it('returns viewers in presence order with the total', async () => {
    MockApiClient.addMockResponse({
      url: presenceUrl,
      method: 'PUT',
      body: {
        heartbeatIntervalMs: 5000,
        total: 7,
        viewers: [
          {userId: viewer.id, lastSeen: '2024-01-01T00:00:00Z', active: true},
          {userId: bob.id, lastSeen: '2023-12-31T22:00:00Z', active: false},
          {userId: '404', lastSeen: '2023-12-31T20:00:00Z', active: false},
        ],
      },
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/members/',
      body: [MemberFixture({user: bob}), MemberFixture({user: viewer})],
    });

    const {result} = renderHookWithProviders(() =>
      useInvestigationViewers('investigation-1')
    );

    await waitFor(() => expect(result.current.users).toHaveLength(2));
    expect(result.current.users.map(user => user.name)).toEqual([
      'Alice Smith',
      'Bob Diaz',
    ]);
    expect(result.current.total).toBe(7);
    expect(result.current.isLoading).toBe(false);
  });

  it('emphasizes who is viewing now and mutes earlier viewers with when they viewed', async () => {
    MockApiClient.addMockResponse({
      url: presenceUrl,
      method: 'PUT',
      body: {
        heartbeatIntervalMs: 5000,
        total: 2,
        viewers: [
          {userId: viewer.id, lastSeen: new Date().toISOString(), active: true},
          {
            userId: bob.id,
            lastSeen: new Date(Date.now() - 2 * 60 * 60 * 1000).toISOString(),
            active: false,
          },
        ],
      },
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/members/',
      body: [MemberFixture({user: viewer}), MemberFixture({user: bob})],
    });

    const {result} = renderHookWithProviders(() =>
      useInvestigationViewers('investigation-1')
    );

    await waitFor(() => expect(result.current.users).toHaveLength(2));
    const [alice, bobViewer] = result.current.users;
    expect(result.current.getUserStatus(alice!)).toEqual({description: 'viewing now'});
    expect(result.current.getViewedTime(alice!)).toBe('Now');
    expect(result.current.getUserStatus(bobViewer!)).toEqual({
      variant: 'muted',
      description: 'viewed 2 hours ago',
    });
    expect(result.current.getViewedTime(bobViewer!)).toBe('2 hours ago');
    expect(result.current.getUserStatus(UserFixture({id: 'unknown'}))).toBeUndefined();
    expect(result.current.getViewedTime(UserFixture({id: 'unknown'}))).toBeUndefined();
  });

  it('loads while the viewers are resolved to members', async () => {
    mockPresence(1);
    let releaseMembers!: () => void;
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/members/',
      body: [MemberFixture({user: viewer})],
      asyncDelay: new Promise<void>(resolve => {
        releaseMembers = resolve;
      }),
    });

    const {result} = renderHookWithProviders(() =>
      useInvestigationViewers('investigation-1')
    );

    await waitFor(() => expect(result.current.isLoading).toBe(true));
    expect(result.current.users).toEqual([]);
    act(() => releaseMembers());
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.users.map(user => user.name)).toEqual(['Alice Smith']);
  });

  it('is not loading when nobody has viewed', async () => {
    const heartbeat = mockPresence(0);
    const members = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/members/',
      body: [],
    });

    const {result} = renderHookWithProviders(() =>
      useInvestigationViewers('investigation-1')
    );

    await waitFor(() => expect(result.current.total).toBe(0));
    expect(heartbeat).toHaveBeenCalled();
    expect(result.current.isLoading).toBe(false);
    expect(result.current.users).toEqual([]);
    expect(members).not.toHaveBeenCalled();
  });
});
