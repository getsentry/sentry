import {act, render, screen} from 'sentry-test/reactTestingLibrary';

import {makeSentryContinuousProfile} from 'sentry/utils/profiling/profile/testUtils';

import {ProfileGroupProvider, useProfileGroup} from './profileGroupProvider';

const input = makeSentryContinuousProfile({
  profile: {
    samples: [
      {timestamp: 1, stack_id: 0, thread_id: '0'},
      {timestamp: 2, stack_id: 0, thread_id: '0'},
      {timestamp: 1, stack_id: 0, thread_id: '1'},
      {timestamp: 2, stack_id: 0, thread_id: '1'},
    ],
    frames: [{function: 'foo', in_app: true}],
    stacks: [[0]],
  },
});

const onProfileGroup = jest.fn();

function ActiveProfileIndex() {
  const profileGroup = useProfileGroup();
  onProfileGroup(profileGroup);
  return <div>active profile: {profileGroup.activeProfileIndex}</div>;
}

function TestProvider({
  input: profileInput,
  type = 'flamechart',
}: Partial<Pick<React.ComponentProps<typeof ProfileGroupProvider>, 'input' | 'type'>>) {
  return (
    <ProfileGroupProvider input={profileInput ?? null} traceID="trace" type={type}>
      <ActiveProfileIndex />
    </ProfileGroupProvider>
  );
}

describe('ProfileGroupProvider', () => {
  beforeEach(() => {
    onProfileGroup.mockClear();
  });

  it('activates the current URL thread when tid changes before the profile loads', async () => {
    const {rerender, router} = render(<TestProvider />, {
      initialRouterConfig: {location: {pathname: '/', query: {tid: '0'}}},
    });

    act(() => router.navigate('/?tid=1'));
    rerender(<TestProvider input={input} />);

    expect(await screen.findByText('active profile: 1')).toBeInTheDocument();
  });

  it('activates the current URL thread when the type changes after tid changes', async () => {
    const {rerender, router} = render(<TestProvider input={input} />, {
      initialRouterConfig: {location: {pathname: '/', query: {tid: '0'}}},
    });

    act(() => router.navigate('/?tid=1'));
    rerender(<TestProvider input={input} type="flamegraph" />);

    expect(await screen.findByText('active profile: 1')).toBeInTheDocument();
  });

  it('keeps the imported profile group when only tid changes', () => {
    const {rerender, router} = render(<TestProvider input={input} />, {
      initialRouterConfig: {location: {pathname: '/', query: {tid: '0'}}},
    });
    const initialProfileGroup = onProfileGroup.mock.lastCall?.[0];

    act(() => router.navigate('/?tid=1'));
    rerender(<TestProvider input={input} />);

    expect(router.location.query.tid).toBe('1');
    expect(onProfileGroup.mock.lastCall?.[0]).toBe(initialProfileGroup);
  });
});
