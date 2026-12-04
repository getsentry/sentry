import {EventFixture} from 'sentry-fixture/event';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {ContextCard} from 'sentry/components/events/contexts/contextCard';

import {
  getAndroidNavigationContextData,
  type AndroidNavigationContext,
} from './androidNavigation';

const MOCK_ANDROID_NAVIGATION_CONTEXT: AndroidNavigationContext = {
  back_stack: [{entry: '/Home'}, {entry: '/Checkout', entry_arguments: {id: '42'}}],
  // Extra data is still valid and preserved
  extra_data: 'something',
  unknown_key: 123,
};

const MOCK_REDACTION = {extra_data: {'': {rem: [['organization:0', 's', 0, 0]], len: 9}}};

describe('AndroidNavigationContext', () => {
  it('returns values according to the parameters', () => {
    expect(
      getAndroidNavigationContextData({data: MOCK_ANDROID_NAVIGATION_CONTEXT})
    ).toEqual([
      {
        key: 'back_stack',
        subject: 'Back Stack',
        value: MOCK_ANDROID_NAVIGATION_CONTEXT.back_stack,
      },
      {key: 'extra_data', subject: 'extra_data', value: 'something', meta: undefined},
      {key: 'unknown_key', subject: 'unknown_key', value: 123, meta: undefined},
    ]);
  });

  it('renders with meta annotations correctly', () => {
    const event = EventFixture({_meta: {contexts: {android_navigation: MOCK_REDACTION}}});

    render(
      <ContextCard
        event={event}
        type="android_navigation"
        alias="android_navigation"
        value={{...MOCK_ANDROID_NAVIGATION_CONTEXT, extra_data: ''}}
      />
    );

    expect(screen.getByText('Navigation')).toBeInTheDocument();
    expect(screen.getByText('Back Stack')).toBeInTheDocument();
    expect(screen.getByText(/redacted/)).toBeInTheDocument();
  });
});
