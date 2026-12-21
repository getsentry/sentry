import {useEffect} from 'react';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {TransitionChart} from './transitionChart';

describe('TransitionChart', () => {
  const onMount = jest.fn();

  function Child() {
    useEffect(() => {
      onMount();
    }, []);
    return <div>chart</div>;
  }

  it('shows a loading panel when loading without reloading', () => {
    render(
      <TransitionChart loading reloading={false}>
        <Child />
      </TransitionChart>
    );

    expect(screen.getByTestId('events-request-loading')).toBeInTheDocument();
    expect(screen.queryByText('chart')).not.toBeInTheDocument();
  });

  it('does not remount children when re-rendered with the same props', () => {
    const {rerender} = render(
      <TransitionChart loading={false} reloading={false}>
        <Child />
      </TransitionChart>
    );

    rerender(
      <TransitionChart loading={false} reloading={false}>
        <Child />
      </TransitionChart>
    );

    expect(onMount).toHaveBeenCalledTimes(1);
  });

  it('does not remount children when reloading starts', () => {
    const {rerender} = render(
      <TransitionChart loading={false} reloading={false}>
        <Child />
      </TransitionChart>
    );

    rerender(
      <TransitionChart loading={false} reloading>
        <Child />
      </TransitionChart>
    );

    expect(screen.getByText('chart')).toBeInTheDocument();
    expect(onMount).toHaveBeenCalledTimes(1);
  });

  it('remounts children when reloading finishes', () => {
    const {rerender} = render(
      <TransitionChart loading={false} reloading>
        <Child />
      </TransitionChart>
    );

    rerender(
      <TransitionChart loading={false} reloading={false}>
        <Child />
      </TransitionChart>
    );

    expect(onMount).toHaveBeenCalledTimes(2);
  });

  it('does not remount children when re-rendered while loading and reloading', () => {
    const {rerender} = render(
      <TransitionChart loading reloading>
        <Child />
      </TransitionChart>
    );

    rerender(
      <TransitionChart loading reloading>
        <Child />
      </TransitionChart>
    );

    expect(onMount).toHaveBeenCalledTimes(1);
  });

  it('remounts children each time reloading finishes', () => {
    const {rerender} = render(
      <TransitionChart loading={false} reloading>
        <Child />
      </TransitionChart>
    );

    rerender(
      <TransitionChart loading={false} reloading={false}>
        <Child />
      </TransitionChart>
    );

    rerender(
      <TransitionChart loading={false} reloading>
        <Child />
      </TransitionChart>
    );

    rerender(
      <TransitionChart loading={false} reloading={false}>
        <Child />
      </TransitionChart>
    );

    expect(onMount).toHaveBeenCalledTimes(3);
  });

  it('remounts children when loading starts while reloading', () => {
    const {rerender} = render(
      <TransitionChart loading={false} reloading>
        <Child />
      </TransitionChart>
    );

    rerender(
      <TransitionChart loading reloading>
        <Child />
      </TransitionChart>
    );

    expect(onMount).toHaveBeenCalledTimes(2);
  });

  it('remounts children once when loading and reloading finish together', () => {
    const {rerender} = render(
      <TransitionChart loading reloading>
        <Child />
      </TransitionChart>
    );

    rerender(
      <TransitionChart loading={false} reloading={false}>
        <Child />
      </TransitionChart>
    );

    expect(onMount).toHaveBeenCalledTimes(2);
  });

  it('remounts children when loading and reloading start together', () => {
    const {rerender} = render(
      <TransitionChart loading={false} reloading={false}>
        <Child />
      </TransitionChart>
    );

    rerender(
      <TransitionChart loading reloading>
        <Child />
      </TransitionChart>
    );

    expect(onMount).toHaveBeenCalledTimes(2);
  });

  it('remounts children when loading finishes while reloading', () => {
    const {rerender} = render(
      <TransitionChart loading reloading>
        <Child />
      </TransitionChart>
    );

    rerender(
      <TransitionChart loading={false} reloading>
        <Child />
      </TransitionChart>
    );

    expect(onMount).toHaveBeenCalledTimes(2);
  });
});
