import {TeamFixture} from 'sentry-fixture/team';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {AvatarList} from '@sentry/scraps/avatar';

describe('AvatarList', () => {
  const user = UserFixture();
  const team = TeamFixture();

  it('renders with user letter avatars', () => {
    const users = [
      {...user, id: '1', name: 'AB'},
      {...user, id: '2', name: 'BC'},
    ];

    render(<AvatarList users={users} />);
    expect(screen.getByText('A')).toBeInTheDocument();
    expect(screen.getByText('B')).toBeInTheDocument();
    expect(screen.queryByTestId('avatarList-collapsedavatars')).not.toBeInTheDocument();
  });

  it('renders with all avatars if count is max + 1 users', () => {
    const users = [
      {...user, id: '1', name: 'AB'},
      {...user, id: '2', name: 'BC'},
      {...user, id: '3', name: 'CD'},
      {...user, id: '4', name: 'DE'},
      {...user, id: '5', name: 'EF'},
      {...user, id: '6', name: 'FG'},
    ];

    render(<AvatarList users={users} />);
    expect(screen.getByText(users[0]!.name.charAt(0))).toBeInTheDocument();
    expect(screen.getByText(users[1]!.name.charAt(0))).toBeInTheDocument();
    expect(screen.getByText(users[2]!.name.charAt(0))).toBeInTheDocument();
    expect(screen.getByText(users[3]!.name.charAt(0))).toBeInTheDocument();
    expect(screen.getByText(users[4]!.name.charAt(0))).toBeInTheDocument();
    expect(screen.getByText(users[5]!.name.charAt(0))).toBeInTheDocument();
    expect(screen.queryByTestId('avatarList-collapsedavatars')).not.toBeInTheDocument();
  });

  it('renders with collapsed avatar count if > max + 1 users', () => {
    const users = [
      {...user, id: '1', name: 'AB'},
      {...user, id: '2', name: 'BC'},
      {...user, id: '3', name: 'CD'},
      {...user, id: '4', name: 'DE'},
      {...user, id: '5', name: 'EF'},
      {...user, id: '6', name: 'FG'},
      {...user, id: '7', name: 'GH'},
    ];

    render(<AvatarList users={users} />);
    expect(screen.getByText(users[0]!.name.charAt(0))).toBeInTheDocument();
    expect(screen.getByText(users[1]!.name.charAt(0))).toBeInTheDocument();
    expect(screen.getByText(users[2]!.name.charAt(0))).toBeInTheDocument();
    expect(screen.getByText(users[3]!.name.charAt(0))).toBeInTheDocument();
    expect(screen.getByText(users[4]!.name.charAt(0))).toBeInTheDocument();
    expect(screen.queryByText(users[5]!.name.charAt(0))).not.toBeInTheDocument();
    expect(screen.getByTestId('avatarList-collapsedavatars')).toHaveTextContent('+2');
  });

  it('renders with team avatars', () => {
    const users = [
      {...user, id: '1', name: 'CD'},
      {...user, id: '2', name: 'DE'},
    ];
    const teams = [
      {...team, id: '1', name: 'A', slug: 'A', type: 'team'},
      {...team, id: '2', name: 'B', slug: 'B', type: 'team'},
    ];

    render(<AvatarList users={users} teams={teams} />);
    expect(screen.getByText('A')).toBeInTheDocument();
    expect(screen.getByText('B')).toBeInTheDocument();
    expect(screen.getByText('C')).toBeInTheDocument();
    expect(screen.getByText('D')).toBeInTheDocument();
    expect(screen.queryByTestId('avatarList-collapsedavatars')).not.toBeInTheDocument();
  });

  it('renders with collapsed avatar count if > 5 teams', () => {
    const teams = [
      {...team, id: '1', name: 'A', slug: 'A', type: 'team'},
      {...team, id: '2', name: 'B', slug: 'B', type: 'team'},
    ];

    render(<AvatarList users={[]} teams={teams} />);
    expect(screen.getByText('A')).toBeInTheDocument();
    expect(screen.getByText('B')).toBeInTheDocument();
    expect(screen.queryByTestId('avatarList-collapsedavatars')).not.toBeInTheDocument();
  });

  it('counts people the client has not loaded when totalUsers is set', () => {
    const users = [
      {...user, id: '1', name: 'AB'},
      {...user, id: '2', name: 'BC'},
      {...user, id: '3', name: 'CD'},
    ];

    render(<AvatarList users={users} maxVisibleAvatars={2} totalUsers={10} />);
    expect(screen.getByText('A')).toBeInTheDocument();
    expect(screen.getByText('B')).toBeInTheDocument();
    expect(screen.queryByText('C')).not.toBeInTheDocument();
    expect(screen.getByTestId('avatarList-collapsedavatars')).toHaveTextContent('+8');
  });

  it('counts each team once beside the total users', () => {
    const users = [
      {...user, id: '1', name: 'AB'},
      {...user, id: '2', name: 'BC'},
      {...user, id: '3', name: 'CD'},
    ];
    const teams = [
      {...team, id: '1', name: 'X', slug: 'X', type: 'team'},
      {...team, id: '2', name: 'Y', slug: 'Y', type: 'team'},
    ];

    render(<AvatarList users={users} teams={teams} totalUsers={10} />);
    expect(screen.getByTestId('avatarList-collapsedavatars')).toHaveTextContent('+7');
  });

  it('keeps a +1 chip when the one hidden user is only on the server, beside teams', () => {
    const users = [
      {...user, id: '1', name: 'AB'},
      {...user, id: '2', name: 'BC'},
      {...user, id: '3', name: 'CD'},
    ];
    const teams = [
      {...team, id: '1', name: 'X', slug: 'X', type: 'team'},
      {...team, id: '2', name: 'Y', slug: 'Y', type: 'team'},
    ];

    render(<AvatarList users={users} teams={teams} totalUsers={4} />);
    expect(screen.getByText('A')).toBeInTheDocument();
    expect(screen.getByText('X')).toBeInTheDocument();
    expect(screen.getByTestId('avatarList-collapsedavatars')).toHaveTextContent('+1');
  });

  it('keeps a +1 chip when the one hidden person is only on the server', () => {
    const users = [
      {...user, id: '1', name: 'AB'},
      {...user, id: '2', name: 'BC'},
    ];

    render(<AvatarList users={users} maxVisibleAvatars={2} totalUsers={3} />);
    expect(screen.getByText('A')).toBeInTheDocument();
    expect(screen.getByText('B')).toBeInTheDocument();
    expect(screen.getByTestId('avatarList-collapsedavatars')).toHaveTextContent('+1');
  });

  it('folds a single loaded hidden person when totalUsers equals the loaded count', () => {
    const users = [
      {...user, id: '1', name: 'AB'},
      {...user, id: '2', name: 'BC'},
      {...user, id: '3', name: 'CD'},
    ];

    render(<AvatarList users={users} maxVisibleAvatars={2} totalUsers={3} />);
    expect(screen.getByText('A')).toBeInTheDocument();
    expect(screen.getByText('B')).toBeInTheDocument();
    expect(screen.getByText('C')).toBeInTheDocument();
    expect(screen.queryByTestId('avatarList-collapsedavatars')).not.toBeInTheDocument();
  });

  it('shows no collapsed chip when totalUsers equals the loaded users', () => {
    const users = [
      {...user, id: '1', name: 'AB'},
      {...user, id: '2', name: 'BC'},
    ];

    render(<AvatarList users={users} totalUsers={2} />);
    expect(screen.getByText('A')).toBeInTheDocument();
    expect(screen.getByText('B')).toBeInTheDocument();
    expect(screen.queryByTestId('avatarList-collapsedavatars')).not.toBeInTheDocument();
  });

  it('ignores a totalUsers below the loaded count', () => {
    const users = [
      {...user, id: '1', name: 'AB'},
      {...user, id: '2', name: 'BC'},
      {...user, id: '3', name: 'CD'},
      {...user, id: '4', name: 'DE'},
    ];

    render(<AvatarList users={users} maxVisibleAvatars={2} totalUsers={1} />);
    expect(screen.getByText('A')).toBeInTheDocument();
    expect(screen.getByText('B')).toBeInTheDocument();
    expect(screen.queryByText('C')).not.toBeInTheDocument();
    expect(screen.getByTestId('avatarList-collapsedavatars')).toHaveTextContent('+2');
  });

  it('asks for the variant of each visible user only', () => {
    const users = [
      {...user, id: '1', name: 'AB'},
      {...user, id: '2', name: 'BC'},
      {...user, id: '3', name: 'CD'},
      {...user, id: '4', name: 'DE'},
    ];
    const getAvatarVariant = jest.fn((u: {id: string}) =>
      u.id === '1' ? 'default' : 'muted'
    );

    render(
      <AvatarList
        users={users}
        maxVisibleAvatars={2}
        getAvatarVariant={getAvatarVariant}
      />
    );
    expect(getAvatarVariant).toHaveBeenCalledWith(users[0]);
    expect(getAvatarVariant).toHaveBeenCalledWith(users[1]);
    expect(getAvatarVariant).not.toHaveBeenCalledWith(users[2]);
    expect(getAvatarVariant).not.toHaveBeenCalledWith(users[3]);
    expect(screen.getByTestId('avatarList-collapsedavatars')).toHaveTextContent('+2');
    for (const avatar of screen.getAllByTestId('letter_avatar-avatar')) {
      expect(avatar).not.toHaveAttribute('variant');
    }
  });

  it('hands the callbacks the very user objects it was given', () => {
    const users = [
      {...user, id: '1', name: 'AB'},
      {...user, id: '2', name: 'BC'},
    ];
    const getAvatarVariant = jest.fn(
      (_user: (typeof users)[number]) => 'default' as const
    );
    const renderTooltip = jest.fn((_user: (typeof users)[number]) => 'tooltip');

    render(
      <AvatarList
        users={users}
        getAvatarVariant={getAvatarVariant}
        renderTooltip={renderTooltip}
      />
    );

    for (const mock of [getAvatarVariant, renderTooltip]) {
      const received = mock.mock.calls.map(([u]) => u);
      expect(received).toHaveLength(2);
      expect(received.find(u => u.id === '1')).toBe(users[0]);
      expect(received.find(u => u.id === '2')).toBe(users[1]);
    }
  });

  it('describes the collapsed avatars in the overflow tooltip', async () => {
    const users = [
      {...user, id: '1', name: 'AB'},
      {...user, id: '2', name: 'BC'},
      {...user, id: '3', name: 'CD'},
    ];

    render(<AvatarList users={users} maxVisibleAvatars={2} totalUsers={10} />);
    await userEvent.hover(screen.getByTestId('avatarList-collapsedavatars'));
    expect(await screen.findByText('8 others')).toBeInTheDocument();
  });

  it('uses the singular in the overflow tooltip for one hidden person', async () => {
    const users = [
      {...user, id: '1', name: 'AB'},
      {...user, id: '2', name: 'BC'},
    ];

    render(<AvatarList users={users} maxVisibleAvatars={2} totalUsers={3} />);
    await userEvent.hover(screen.getByTestId('avatarList-collapsedavatars'));
    expect(await screen.findByText('1 other')).toBeInTheDocument();
  });
});
