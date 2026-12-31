import {render, screen} from 'sentry-test/reactTestingLibrary';

import {TimeAgoCell} from './timeAgoCell';

describe('Time Ago Cell Component', () => {
  it('renders', () => {
    render(<TimeAgoCell date={new Date()} />);

    const text = screen.getByText('a few seconds ago');
    expect(text).toBeInTheDocument();
  });
});
