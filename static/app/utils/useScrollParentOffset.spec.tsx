import {useRef} from 'react';

import {act, render, screen} from 'sentry-test/reactTestingLibrary';
import {triggerResizeObservers} from 'sentry-test/resizeObserver';

import {useScrollParentOffset} from './useScrollParentOffset';

const SCROLLER_TOP = 50;

function TestComponent() {
  const ref = useRef<HTMLDivElement>(null);
  const {offset, scrollElement} = useScrollParentOffset(ref);

  return (
    <div data-test-id="scroller" style={{overflowY: 'auto'}}>
      <div>
        <div ref={ref} data-test-id="list" />
      </div>
      <output>{`${scrollElement?.dataset.testId}: ${offset}`}</output>
    </div>
  );
}

describe('useScrollParentOffset', () => {
  let contentAbove: number;

  beforeEach(() => {
    contentAbove = 100;
    // jsdom does no layout, so place the list below the content above it.
    jest
      .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockImplementation(function (this: HTMLElement) {
        const scrollTop = this.parentElement?.closest(
          '[data-test-id="scroller"]'
        )?.scrollTop;
        return new DOMRect(
          0,
          scrollTop === undefined ? SCROLLER_TOP : SCROLLER_TOP + contentAbove - scrollTop
        );
      });
  });

  it('finds the scroller and the offset within its content', () => {
    render(<TestComponent />);

    expect(screen.getByRole('status')).toHaveTextContent('scroller: 100');
  });

  it('updates when the content above resizes, regardless of the scroll position', () => {
    render(<TestComponent />);

    screen.getByTestId('scroller').scrollTop = 30;
    act(triggerResizeObservers);
    expect(screen.getByRole('status')).toHaveTextContent('scroller: 100');

    contentAbove = 160;
    act(triggerResizeObservers);
    expect(screen.getByRole('status')).toHaveTextContent('scroller: 160');
  });
});
