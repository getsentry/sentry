import {EventFixture} from 'sentry-fixture/event';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {ContextCard} from 'sentry/components/events/contexts/contextCard';

import {getNavigationContextData, type NavigationContext} from './navigation';

const MOCK_NAVIGATION_CONTEXT: NavigationContext = {
  back_stack: [{entry: '/Home'}, {entry: '/Checkout', entry_arguments: {id: '42'}}],
  // Extra data is still valid and preserved
  extra_data: 'something',
  unknown_key: 123,
};

const MOCK_REDACTION = {extra_data: {'': {rem: [['organization:0', 's', 0, 0]], len: 9}}};

describe('NavigationContext', () => {
  it('returns values according to the parameters', () => {
    expect(getNavigationContextData({data: MOCK_NAVIGATION_CONTEXT})).toEqual([
      {
        key: 'back_stack',
        subject: 'Back Stack',
        value: MOCK_NAVIGATION_CONTEXT.back_stack,
      },
      {key: 'extra_data', subject: 'extra_data', value: 'something', meta: undefined},
      {key: 'unknown_key', subject: 'unknown_key', value: 123, meta: undefined},
    ]);
  });

  it('renders with meta annotations correctly', () => {
    const event = EventFixture({_meta: {contexts: {navigation: MOCK_REDACTION}}});

    render(
      <ContextCard
        event={event}
        type="navigation"
        alias="navigation"
        value={{...MOCK_NAVIGATION_CONTEXT, extra_data: ''}}
      />
    );

    expect(screen.getByText('Navigation')).toBeInTheDocument();
    expect(screen.getByText('Back Stack')).toBeInTheDocument();
    expect(screen.getByText(/redacted/)).toBeInTheDocument();
  });
});
