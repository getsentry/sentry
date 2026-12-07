import {TeamFixture} from 'sentry-fixture/team';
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
        participants={[
          {...participant, type: 'user'},
          {...TeamFixture({id: '3', slug: 'backend'}), type: 'team'},
        ]}
        seenBy={[
          {...participant, lastSeen},
          {...viewer, lastSeen},
        ]}
      />
    );

    const trigger = screen.getByRole('button', {name: 'Participants and viewers'});
    await userEvent.click(trigger);
    const participating = within(screen.getByRole('region', {name: 'Participating'}));
    expect(participating.getByText('Alex Reed')).toBeInTheDocument();
    expect(participating.queryByRole('time')).not.toBeInTheDocument();
    expect(participating.getByText('#backend')).toBeInTheDocument();
    const viewers = within(screen.getByRole('region', {name: 'Viewers'}));
    expect(viewers.queryByText('Alex Reed')).not.toBeInTheDocument();
    expect(viewers.getByText('Sam Lee')).toBeInTheDocument();
    expect(viewers.getByText('1h ago')).toBeInTheDocument();

    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('shows only viewers when nobody is participating', async () => {
    render(<PeopleSection participants={[]} seenBy={[viewer]} />);
    await userEvent.click(screen.getByRole('button', {name: 'Participants and viewers'}));
    expect(screen.getByRole('region', {name: 'Viewers'})).toBeInTheDocument();
    expect(screen.queryByRole('region', {name: 'Participating'})).not.toBeInTheDocument();
  });

  it('hides the section when only the current user has viewed the issue', () => {
    render(<PeopleSection participants={[]} seenBy={[UserFixture()]} />);
    expect(
      screen.queryByRole('button', {name: 'Participants and viewers'})
    ).not.toBeInTheDocument();
  });
});
