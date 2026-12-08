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

  function renderChart(loading: boolean, reloading: boolean) {
    return (
      <TransitionChart loading={loading} reloading={reloading}>
        <Child />
      </TransitionChart>
    );
  }

  beforeEach(() => {
    onMount.mockClear();
  });

  it('shows a loading panel while loading', () => {
    render(renderChart(true, false));
    expect(screen.getByTestId('events-request-loading')).toBeInTheDocument();
    expect(screen.queryByText('chart')).not.toBeInTheDocument();
  });

  it('remounts children after reloading finishes', () => {
    const {rerender} = render(renderChart(false, false));
    expect(onMount).toHaveBeenCalledTimes(1);

    rerender(renderChart(false, true));
    expect(screen.getByText('chart')).toBeInTheDocument();
    expect(onMount).toHaveBeenCalledTimes(1);

    rerender(renderChart(false, false));
    expect(onMount).toHaveBeenCalledTimes(2);
  });

  it('does not remount children on re-render without prop changes', () => {
    const {rerender} = render(renderChart(false, false));
    rerender(renderChart(false, false));
    expect(onMount).toHaveBeenCalledTimes(1);
  });

  it('remounts children when loading changes while reloading', () => {
    const {rerender} = render(renderChart(true, true));
    expect(onMount).toHaveBeenCalledTimes(1);

    rerender(renderChart(false, true));
    expect(onMount).toHaveBeenCalledTimes(2);
  });
});
