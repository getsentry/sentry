import {TeamFixture} from 'sentry-fixture/team';
import {UserFixture} from 'sentry-fixture/user';

import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {ParticipantList} from './participantList';

describe('ParticipantList', () => {
  it('opens on a completed tap and dismisses when tapping outside', async () => {
    const touch = userEvent.setup();
    render(<ParticipantList teams={[]} participating={[UserFixture()]} viewers={[]} />);
    const trigger = screen.getByRole('button', {name: 'Participants and viewers'});

    await touch.pointer({keys: '[TouchA>]', target: trigger});
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    await touch.pointer('[/TouchA]');
    expect(screen.getByRole('dialog')).toBeVisible();
    await touch.pointer({keys: '[TouchA]', target: document.body});
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('shows the flyout while hovering the avatars or the list without moving focus', async () => {
    const pointer = userEvent.setup();
    render(<ParticipantList teams={[]} participating={[UserFixture()]} viewers={[]} />);
    const trigger = screen.getByRole('button', {name: 'Participants and viewers'});
    await pointer.hover(trigger);
    const dialog = screen.getByRole('dialog', {name: 'Participants and viewers'});
    expect(dialog).toBeVisible();
    expect(document.body).toHaveFocus();

    await pointer.hover(dialog);
    expect(dialog).toBeVisible();
    await pointer.unhover(dialog);
    await waitFor(() => expect(dialog).not.toBeInTheDocument());
  });

  it('dismisses the hover flyout with Escape', async () => {
    render(<ParticipantList teams={[]} participating={[UserFixture()]} viewers={[]} />);
    await userEvent.hover(screen.getByRole('button', {name: 'Participants and viewers'}));
    expect(screen.getByRole('dialog')).toBeVisible();
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('opens and closes the shared popover from the avatar stack', async () => {
    const team = TeamFixture({slug: 'backend', memberCount: 3});
    render(<ParticipantList teams={[team]} participating={[]} viewers={[]} />);

    const trigger = screen.getByRole('button', {name: 'Participants and viewers'});
    await userEvent.click(trigger);
    const dialog = within(screen.getByRole('dialog', {name: 'Participants and viewers'}));
    expect(dialog.getByText('#backend')).toBeVisible();
    expect(dialog.getByText('3 members')).toBeVisible();
    expect(dialog.queryByRole('region', {name: 'Viewers'})).not.toBeInTheDocument();

    await userEvent.click(trigger);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('falls back to an email when a participant has no name', async () => {
    const user = UserFixture({name: '', email: 'user@example.com'});
    render(<ParticipantList teams={[]} participating={[user]} viewers={[]} />);

    await userEvent.click(screen.getByRole('button', {name: 'Participants and viewers'}));
    const participating = within(screen.getByRole('region', {name: 'Participating'}));
    expect(participating.getByText(user.email)).toBeVisible();
  });
});
