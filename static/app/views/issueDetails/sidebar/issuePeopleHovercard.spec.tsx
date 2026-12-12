import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {IssuePeopleHovercard} from './issuePeopleHovercard';

describe('IssuePeopleHovercard', () => {
  it('shows participants when the avatar stack receives keyboard focus', async () => {
    const participant = UserFixture();
    render(<IssuePeopleHovercard participating={[participant]} viewers={[]} />);

    await userEvent.tab();
    expect(screen.getByRole('group', {name: 'Participants and viewers'})).toHaveFocus();
    const participating = within(
      await screen.findByRole('region', {name: 'Participating'})
    );
    expect(participating.getByText(participant.name)).toBeVisible();
    expect(screen.queryByRole('region', {name: 'Viewers'})).not.toBeInTheDocument();
  });

  it('falls back to an email when a participant has no name', async () => {
    const participant = UserFixture({name: '', email: 'user@example.com'});
    render(<IssuePeopleHovercard participating={[participant]} viewers={[]} />);

    await userEvent.hover(screen.getByRole('group', {name: 'Participants and viewers'}));
    const participating = within(screen.getByRole('region', {name: 'Participating'}));
    expect(participating.getByText(participant.email)).toBeVisible();
  });
});
