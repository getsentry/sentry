import {createRef} from 'react';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {PrimaryNavigation} from './components';

describe('PrimaryNavigation.Button', () => {
  it('passes both buttonProps.ref and ref to the button', () => {
    const overlayTriggerRef = createRef<HTMLButtonElement>();
    const ref = createRef<HTMLButtonElement>();

    render(
      <PrimaryNavigation.Button
        analyticsKey="test"
        label="Test button"
        buttonProps={{ref: overlayTriggerRef, icon: null}}
        ref={ref}
      />
    );

    const button = screen.getByRole('button', {name: 'Test button'});
    expect(overlayTriggerRef.current).toBe(button);
    expect(ref.current).toBe(button);
  });
});
