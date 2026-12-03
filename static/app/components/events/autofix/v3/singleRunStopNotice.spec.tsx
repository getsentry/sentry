import {render, screen} from 'sentry-test/reactTestingLibrary';

import {SingleRunStopNotice} from './singleRunStopNotice';

describe('SingleRunStopNotice', () => {
  it('shows the next step and why Seer stopped', () => {
    render(
      <SingleRunStopNotice
        stop={{
          reason:
            'The error comes from a flaky upstream. It recovers on retry, so no code change helps.',
          suggestion: 'Ignore the issue until it escalates.',
        }}
      />
    );

    expect(screen.getByText('Next Step')).toBeInTheDocument();
    expect(screen.getByText('Ignore the issue until it escalates.')).toBeInTheDocument();
    expect(
      screen.getByText(
        'The error comes from a flaky upstream. It recovers on retry, so no code change helps.'
      )
    ).toBeInTheDocument();
  });
});
