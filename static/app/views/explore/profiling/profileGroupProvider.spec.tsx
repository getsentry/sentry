import {render, screen} from 'sentry-test/reactTestingLibrary';
import {setWindowLocation} from 'sentry-test/utils';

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

type TestProviderProps = Partial<
  Pick<
    React.ComponentProps<typeof ProfileGroupProvider>,
    'frameFilter' | 'input' | 'traceID' | 'type'
  >
>;

function TestProvider({
  frameFilter,
  input: profileInput,
  traceID = 'trace',
  type = 'flamechart',
}: TestProviderProps) {
  return (
    <ProfileGroupProvider
      frameFilter={frameFilter}
      input={profileInput ?? null}
      traceID={traceID}
      type={type}
    >
      <ActiveProfileIndex />
    </ProfileGroupProvider>
  );
}

const initialRouterConfig = {location: {pathname: '/', query: {tid: '0'}}};

function navigateToThread(router: ReturnType<typeof render>['router'], tid: string) {
  setWindowLocation(`http://localhost/?tid=${tid}`);
  router.navigate(`/?tid=${tid}`);
}

describe('ProfileGroupProvider', () => {
  beforeEach(() => {
    onProfileGroup.mockClear();
    setWindowLocation('http://localhost/?tid=0');
  });

  it('activates the current URL thread when tid changes before the profile loads', async () => {
    const {rerender, router} = render(<TestProvider />, {initialRouterConfig});

    navigateToThread(router, '1');
    rerender(<TestProvider input={input} />);

    expect(await screen.findByText('active profile: 1')).toBeInTheDocument();
  });

  it.each<[string, TestProviderProps]>([
    ['frameFilter', {frameFilter: () => true}],
    ['traceID', {traceID: 'other-trace'}],
    ['type', {type: 'flamegraph'}],
  ])(
    'activates the current URL thread when the %s changes after tid changes',
    async (_, changedProps) => {
      const {rerender, router} = render(<TestProvider input={input} />, {
        initialRouterConfig,
      });

      navigateToThread(router, '1');
      rerender(<TestProvider input={input} {...changedProps} />);

      expect(await screen.findByText('active profile: 1')).toBeInTheDocument();
    }
  );

  it('keeps the imported profile group when only tid changes', () => {
    const {rerender, router} = render(<TestProvider input={input} />, {
      initialRouterConfig,
    });
    const initialProfileGroup = onProfileGroup.mock.lastCall?.[0];

    navigateToThread(router, '1');
    rerender(<TestProvider input={input} />);

    expect(onProfileGroup.mock.lastCall?.[0]).toBe(initialProfileGroup);
  });
});
