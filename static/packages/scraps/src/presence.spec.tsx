import {useRef} from 'react';
import {act, render, screen} from '@testing-library/react';

import {Presence, useExitAnimation, useIsPresent} from '@sentry/scraps/presence';

function Animated() {
  const ref = useRef<HTMLDivElement>(null);
  const isPresent = useExitAnimation(ref);
  return (
    <div ref={ref} data-test-id="animated" data-exiting={isPresent ? undefined : ''}>
      content
    </div>
  );
}

function PresentLabel() {
  return <span>{useIsPresent() ? 'present' : 'leaving'}</span>;
}

describe('Presence', () => {
  it('unmounts the child right away when nothing animates', () => {
    const {rerender} = render(
      <Presence>
        <Animated />
      </Presence>
    );
    expect(screen.getByTestId('animated')).toBeInTheDocument();

    rerender(<Presence>{null}</Presence>);

    expect(screen.queryByTestId('animated')).not.toBeInTheDocument();
  });

  it('keeps the child mounted until its exit animations finish', async () => {
    let finishAnimation!: () => void;
    const finished = new Promise<void>(resolve => {
      finishAnimation = resolve;
    });
    const getAnimations = jest.fn(() => [{finished}]);
    Object.defineProperty(HTMLElement.prototype, 'getAnimations', {
      configurable: true,
      value: getAnimations,
    });

    const {rerender} = render(
      <Presence>
        <div>
          <Animated />
          <PresentLabel />
        </div>
      </Presence>
    );
    expect(screen.getByText('present')).toBeInTheDocument();

    rerender(<Presence>{null}</Presence>);

    expect(screen.getByTestId('animated')).toHaveAttribute('data-exiting');
    expect(screen.getByText('leaving')).toBeInTheDocument();

    await act(async () => {
      finishAnimation();
      await finished;
    });

    expect(screen.queryByTestId('animated')).not.toBeInTheDocument();

    Reflect.deleteProperty(HTMLElement.prototype, 'getAnimations');
  });

  it('cancels the exit when the child comes back', async () => {
    let finishAnimation!: () => void;
    const finished = new Promise<void>(resolve => {
      finishAnimation = resolve;
    });
    Object.defineProperty(HTMLElement.prototype, 'getAnimations', {
      configurable: true,
      value: () => [{finished}],
    });

    const {rerender} = render(
      <Presence>
        <Animated />
      </Presence>
    );
    rerender(<Presence>{null}</Presence>);
    rerender(
      <Presence>
        <Animated />
      </Presence>
    );

    await act(async () => {
      finishAnimation();
      await finished;
    });

    expect(screen.getByTestId('animated')).not.toHaveAttribute('data-exiting');

    Reflect.deleteProperty(HTMLElement.prototype, 'getAnimations');
  });
});
