import {MemberFixture} from 'sentry-fixture/member';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {InvestigationPeople} from './presence';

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

describe('InvestigationPeople', () => {
  it('opens distinct lists for viewers and workflow participants', async () => {
    mockPresence(1);
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/members/',
      body: [MemberFixture({user: viewer})],
    });

    render(
      <InvestigationPeople
        investigationId="investigation-1"
        participants={[{name: 'Sam Lee'}, {name: 'Alex Chen', email: 'alex@example.com'}]}
        separator="|"
      />
    );

    const viewed = await screen.findByRole('button', {name: 'viewed'});
    const participating = screen.getByRole('button', {name: 'participating'});
    expect(viewed).toAppearBefore(participating);
    await userEvent.click(viewed);
    expect(await screen.findByText('Alice Smith')).toBeInTheDocument();
    expect(screen.getByText('Jan 1, 2024 12:00 AM')).toBeInTheDocument();
    expect(screen.queryByText('Sam Lee')).not.toBeInTheDocument();

    await userEvent.click(participating);
    expect(await screen.findByText('Sam Lee')).toBeInTheDocument();
    expect(screen.getByText('alex@example.com')).toBeInTheDocument();
  });

  it('includes viewers beyond the presence limit in the overflow count', async () => {
    mockPresence(9);
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/members/',
      body: [MemberFixture({user: viewer})],
    });

    render(<InvestigationPeople investigationId="investigation-1" />);

    expect(await screen.findByText('+8')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'viewed'}));
    expect(await screen.findByText('Showing 1 of 9')).toBeInTheDocument();
    expect(screen.queryByText('participating')).not.toBeInTheDocument();
  });

  it('shows participants when nobody else has viewed the notebook', async () => {
    mockPresence(0);
    render(
      <InvestigationPeople
        investigationId="investigation-1"
        participants={[{name: 'Sam Lee'}]}
        separator="|"
      />
    );

    expect(screen.getByText('|')).toBeInTheDocument();
    expect(screen.queryByText('viewed')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'participating'}));
    expect(await screen.findByText('Sam Lee')).toBeInTheDocument();
  });

  it('omits the groups and separators when both lists are empty', async () => {
    const heartbeat = mockPresence(0);
    render(<InvestigationPeople investigationId="investigation-1" separator="|" />);

    await waitFor(() => expect(heartbeat).toHaveBeenCalled());
    expect(screen.queryByText('|')).not.toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });
});
