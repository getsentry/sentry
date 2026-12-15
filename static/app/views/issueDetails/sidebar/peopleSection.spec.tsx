import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {PeopleSection} from './peopleSection';

describe('PeopleSection', () => {
  const participant = UserFixture({id: '2', name: 'Alex Reed'});
  const viewer = UserFixture({id: '3', name: 'Sam Lee'});

  it('shows last-viewed times only in the Viewers section', async () => {
    const lastSeen = new Date(Date.now() - 60 * 60 * 1000).toISOString();
    render(
      <PeopleSection
        participants={[{...participant, type: 'user'}]}
        seenBy={[
          {...participant, lastSeen},
          {...viewer, lastSeen},
        ]}
      />
    );

    const trigger = screen.getByRole('group', {name: 'Participants and viewers'});
    await userEvent.hover(trigger);
    const participating = within(screen.getByRole('region', {name: 'Participating'}));
    expect(participating.getByText('Alex Reed')).toBeInTheDocument();
    expect(participating.queryByRole('time')).not.toBeInTheDocument();
    const viewers = within(screen.getByRole('region', {name: 'Viewers'}));
    expect(viewers.queryByText('Alex Reed')).not.toBeInTheDocument();
    expect(viewers.getByText('Sam Lee')).toBeInTheDocument();
    expect(viewers.getByText('1h ago')).toBeInTheDocument();
  });

  it('lists participants in viewing order followed by those who have not viewed', async () => {
    const currentUser = UserFixture();
    const unseen = UserFixture({id: '4', name: 'Robin Green'});
    render(
      <PeopleSection
        participants={[
          {...unseen, type: 'user'},
          {...participant, type: 'user'},
          {...currentUser, type: 'user'},
        ]}
        seenBy={[currentUser, participant]}
      />
    );

    await userEvent.hover(screen.getByRole('group', {name: 'Participants and viewers'}));
    const participating = within(screen.getByRole('region', {name: 'Participating'}));
    const seen = participating.getByText(participant.name);
    expect(participating.getByText(currentUser.name)).toAppearBefore(seen);
    expect(seen).toAppearBefore(participating.getByText(unseen.name));
    expect(screen.queryByRole('region', {name: 'Viewers'})).not.toBeInTheDocument();
  });

  it('shows only viewers when nobody is participating', async () => {
    render(<PeopleSection participants={[]} seenBy={[viewer]} />);
    await userEvent.hover(screen.getByRole('group', {name: 'Participants and viewers'}));
    expect(screen.getByRole('region', {name: 'Viewers'})).toBeInTheDocument();
    expect(screen.queryByRole('region', {name: 'Participating'})).not.toBeInTheDocument();
  });

  it('hides the section when only the current user has viewed the issue', () => {
    render(<PeopleSection participants={[]} seenBy={[UserFixture()]} />);
    expect(
      screen.queryByRole('group', {name: 'Participants and viewers'})
    ).not.toBeInTheDocument();
  });
});
