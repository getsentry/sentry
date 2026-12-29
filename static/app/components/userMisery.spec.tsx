import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {UserMisery} from './userMisery';

describe('UserMisery', () => {
  it('shows the translated counts and threshold as a text tooltip', async () => {
    render(
      <UserMisery
        bars={10}
        barHeight={20}
        userMisery={0.06}
        miseryLimit={300}
        miserableUsers={6}
        totalUsers={100}
      />
    );

    await userEvent.hover(screen.getByTestId('score-bar-1'));
    expect(await screen.findByRole('tooltip')).toHaveTextContent(
      '6 out of 100 unique users waited more than 1200ms'
    );
  });

  it('renders no bars when user misery is less than 0.05', () => {
    render(
      <UserMisery
        bars={10}
        barHeight={20}
        userMisery={0.04}
        miseryLimit={300}
        miserableUsers={0}
        totalUsers={100}
      />
    );

    expect(screen.getByTestId('score-bar-0')).toBeInTheDocument();
  });

  it('renders no bars when user misery is equal to 0.05', () => {
    render(
      <UserMisery
        bars={10}
        barHeight={20}
        userMisery={0.05}
        miseryLimit={300}
        miserableUsers={1}
        totalUsers={100}
      />
    );

    expect(screen.getByTestId('score-bar-0')).toBeInTheDocument();
  });

  it('renders one bar when user misery is greater than 0.05', () => {
    render(
      <UserMisery
        bars={10}
        barHeight={20}
        userMisery={0.06}
        miseryLimit={300}
        miserableUsers={1}
        totalUsers={100}
      />
    );

    expect(screen.getByTestId('score-bar-1')).toBeInTheDocument();
  });
});
