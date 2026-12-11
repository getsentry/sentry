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

  it('returns viewers in presence order with the total and their presence', async () => {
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
    expect(result.current.getViewer(viewer.id)).toEqual({
      active: true,
      lastSeen: '2024-01-01T00:00:00Z',
    });
    expect(result.current.getViewer(bob.id)).toEqual({
      active: false,
      lastSeen: '2023-12-31T22:00:00Z',
    });
    expect(result.current.getViewer('unknown')).toBeUndefined();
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
