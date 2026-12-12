import {EventFixture} from 'sentry-fixture/event';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {ContextCard} from 'sentry/components/events/contexts/contextCard';

import {getNonFatalAnrContextData, type NonFatalAnrContext} from './nonFatalAnr';

const MOCK_NON_FATAL_ANR_CONTEXT: NonFatalAnrContext = {
  type: 'non_fatal_anr',
  duration_ms: 714,
  sample_count: 1,
  extra_data: 'something',
};

const MOCK_REDACTION = {
  duration_ms: {'': {rem: [['organization:0', 's', 0, 0]], len: 3}},
};

describe('NonFatalAnrContext', () => {
  it('returns formatted values', () => {
    expect(getNonFatalAnrContextData({data: MOCK_NON_FATAL_ANR_CONTEXT})).toEqual([
      {key: 'duration_ms', subject: 'Duration', value: '714.00ms'},
      {key: 'sample_count', subject: 'Sample Count', value: 1},
      {key: 'extra_data', subject: 'extra_data', value: 'something'},
    ]);
  });

  it('renders with meta annotations correctly', () => {
    const event = EventFixture({_meta: {contexts: {non_fatal_anr: MOCK_REDACTION}}});

    render(
      <ContextCard
        event={event}
        type="non_fatal_anr"
        alias="non_fatal_anr"
        value={{...MOCK_NON_FATAL_ANR_CONTEXT, duration_ms: ''}}
      />
    );

    expect(screen.getByText('Non-Fatal ANR')).toBeInTheDocument();
    expect(screen.getByText('Duration')).toBeInTheDocument();
    expect(screen.getByText(/redacted/)).toBeInTheDocument();
    expect(screen.getByText('Sample Count')).toBeInTheDocument();
    expect(screen.getByText('1')).toBeInTheDocument();
  });
});
